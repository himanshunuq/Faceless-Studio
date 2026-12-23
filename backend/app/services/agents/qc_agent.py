import re
from app.schemas import (
    FinalQcReport,
    QcCategoryScore,
    QcCorrectionRecommendation,
    StoryHandoffPayload,
)

REQUIRED_PHASES: tuple[str, ...] = (
    "DECLARE",
    "ASSESSMENT",
    "ISOLATE",
    "PROCESS",
    "BUILD",
    "REVEAL",
)


def _phase_str(val: object) -> str:
    return val.value if hasattr(val, "value") else str(val)


class FinalQualityControlAgent:
    """Agent 6: Final pre-media-generation quality gate across all 7 dimensions."""

    name = "final_quality_control_agent"

    def evaluate(
        self,
        scenes: list[dict],
        handoff: StoryHandoffPayload | dict,
    ) -> FinalQcReport:
        handoff_model = (
            handoff if isinstance(handoff, StoryHandoffPayload) else StoryHandoffPayload.model_validate(handoff)
        )
        char_map = {c.character_id: c for c in handoff_model.characters}
        obj_map = {o.object_id: o for o in handoff_model.objects}

        critical_errors: list[str] = []
        warnings: list[str] = []
        recommendations: list[QcCorrectionRecommendation] = []

        # --- A. Story Structure (20 pts) ---
        struct_score = 20
        distinct_phases: list[str] = []
        for sc in scenes:
            ph = _phase_str(sc.get("story_phase", ""))
            if not distinct_phases or distinct_phases[-1] != ph:
                distinct_phases.append(ph)

        if not scenes:
            struct_score = 0
            critical_errors.append("Storyboard has 0 scenes.")
            recommendations.append(
                QcCorrectionRecommendation(
                    scene_index=None,
                    problem="Empty storyboard",
                    reason="No scenes were generated.",
                    suggested_correction="Regenerate storyboard from StoryHandoffPayload.",
                    regeneration_recommended=True,
                )
            )
        elif tuple(distinct_phases) != REQUIRED_PHASES:
            missing = [p for p in REQUIRED_PHASES if p not in distinct_phases]
            struct_score = max(0, 20 - 5 * max(1, len(missing)))
            critical_errors.append(
                f"Six-phase sequence invalid: got {distinct_phases}, expected {list(REQUIRED_PHASES)}."
            )
            recommendations.append(
                QcCorrectionRecommendation(
                    scene_index=None,
                    problem="Missing or out-of-order story phases",
                    reason=f"Expected {list(REQUIRED_PHASES)}, found {distinct_phases}.",
                    suggested_correction="Regenerate storyboard preserving DECLARE -> REVEAL sequence.",
                    regeneration_recommended=True,
                )
            )

        # --- B. Character Consistency (15 pts) ---
        char_score = 15
        for idx, sc in enumerate(scenes, start=1):
            c_ids = list(sc.get("character_ids") or [])
            unknown_chars = [cid for cid in c_ids if cid not in char_map]
            if unknown_chars:
                char_score = max(0, char_score - 5)
                critical_errors.append(f"Scene {idx} references undefined character_id(s): {unknown_chars}")
                recommendations.append(
                    QcCorrectionRecommendation(
                        scene_index=idx,
                        problem=f"Undefined character_id(s): {unknown_chars}",
                        reason="ScenePlanningAgent referenced character(s) not in StoryHandoffPayload.",
                        suggested_correction="Remove undefined IDs or define the character in StoryHandoffPayload.",
                        regeneration_recommended=True,
                    )
                )

            img_p = str(sc.get("image_prompt", ""))
            vid_p = str(sc.get("video_prompt", ""))
            # Check canonical features for visible characters
            for cid in c_ids:
                if cid in char_map:
                    c_obj = char_map[cid]
                    if c_obj.name not in img_p and c_obj.distinguishing_features not in img_p:
                        char_score = max(0, char_score - 2)
                        warnings.append(f"Scene {idx} image_prompt may lack canonical identity for '{c_obj.name}'.")

            # Check absent characters are NOT injected into positive prompts
            char_section_img = img_p.split("Objects:")[0].split("Action & Expression:")[0]
            vid_char_section = ""
            if "Visible Characters:" in vid_p:
                vid_char_section = vid_p.split("Visible Characters:")[1].split("Character Motion:")[0]

            for cid, c_obj in char_map.items():
                if cid not in c_ids:
                    if c_obj.name in char_section_img or c_obj.name in vid_char_section:
                        char_score = max(0, char_score - 5)
                        critical_errors.append(
                            f"Scene {idx} introduces absent character '{c_obj.name}' in prompts."
                        )
                        recommendations.append(
                            QcCorrectionRecommendation(
                                scene_index=idx,
                                problem=f"Absent character '{c_obj.name}' appears in prompt",
                                reason=f"'{cid}' is not in Scene {idx} character_ids.",
                                suggested_correction=f"Remove '{c_obj.name}' from Scene {idx} image/video prompt.",
                                regeneration_recommended=True,
                            )
                        )

        # --- C. Object Consistency (15 pts) ---
        obj_score = 15
        for idx, sc in enumerate(scenes, start=1):
            o_ids = list(sc.get("object_ids") or [])
            unknown_objs = [oid for oid in o_ids if oid not in obj_map]
            if unknown_objs:
                obj_score = max(0, obj_score - 5)
                critical_errors.append(f"Scene {idx} references undefined object_id(s): {unknown_objs}")
                recommendations.append(
                    QcCorrectionRecommendation(
                        scene_index=idx,
                        problem=f"Undefined object_id(s): {unknown_objs}",
                        reason="Object ID is not defined in StoryHandoffPayload.",
                        suggested_correction="Use only object_ids from StoryHandoffPayload.",
                        regeneration_recommended=True,
                    )
                )

            img_p = str(sc.get("image_prompt", ""))
            vid_p = str(sc.get("video_prompt", ""))
            vis_desc = str(sc.get("visual_description", "")).lower()

            if o_ids and ("empty nest" in vis_desc or "खाली घोंसला" in str(sc.get("visual_description", ""))):
                obj_score = max(0, obj_score - 5)
                critical_errors.append(f"Scene {idx} describes an empty nest but includes object_ids={o_ids}.")

            for oid, o_obj in obj_map.items():
                if oid not in o_ids:
                    if f"Objects: {o_obj.name}" in img_p or f"Object Physics ({o_obj.name}" in vid_p:
                        obj_score = max(0, obj_score - 5)
                        critical_errors.append(
                            f"Scene {idx} introduces absent object '{o_obj.name}' in prompts."
                        )

        # --- D. Image Prompt Quality (15 pts) ---
        img_score = 15
        for idx, sc in enumerate(scenes, start=1):
            img_p = str(sc.get("image_prompt", "")).strip()
            neg_p = str(sc.get("negative_prompt", "")).strip()
            vis_d = str(sc.get("visual_description", "")).strip()
            if not img_p:
                img_score = max(0, img_score - 5)
                critical_errors.append(f"Scene {idx} is missing image_prompt.")
                recommendations.append(
                    QcCorrectionRecommendation(
                        scene_index=idx,
                        problem="Missing image_prompt",
                        reason="Agent 4 image prompt is empty.",
                        suggested_correction="Run ImagePromptAgent for this scene.",
                        regeneration_recommended=True,
                    )
                )
            if not neg_p:
                img_score = max(0, img_score - 3)
                critical_errors.append(f"Scene {idx} is missing negative_prompt.")
            if not vis_d:
                img_score = max(0, img_score - 2)
                warnings.append(f"Scene {idx} is missing visual_description.")

        # --- E. Animation Prompt Quality & Contradiction Check (15 pts) ---
        anim_score = 15
        for idx, sc in enumerate(scenes, start=1):
            vid_p = str(sc.get("video_prompt", "")).strip()
            img_p = str(sc.get("image_prompt", "")).strip()
            vis_d = str(sc.get("visual_description", "")).strip()
            dur = sc.get("duration_seconds")

            if not vid_p:
                anim_score = max(0, anim_score - 5)
                critical_errors.append(f"Scene {idx} is missing video_prompt.")
                continue

            if dur is not None and f"{dur} seconds" not in vid_p and f"{dur}s" not in vid_p:
                anim_score = max(0, anim_score - 2)
                warnings.append(f"Scene {idx} video_prompt does not explicitly state '{dur} seconds'.")

            if not str(sc.get("start_pose", "")).strip() or not str(sc.get("end_pose", "")).strip():
                anim_score = max(0, anim_score - 2)
                warnings.append(f"Scene {idx} is missing explicit start_pose or end_pose.")

            if not str(sc.get("camera_movement", "")).strip() or not str(sc.get("motion_pacing", "")).strip():
                anim_score = max(0, anim_score - 1)
                warnings.append(f"Scene {idx} is missing camera_movement or motion_pacing.")

            # Contradiction check: wings stuck in story/image vs fruit stuck in beak/mouth in animation
            story_ref = f"{img_p} {vis_d} " + " ".join(p.narration for p in handoff_model.phases)
            wings_stuck_expected = bool(
                re.search(r"(wings?.*(stuck|glued)|glued.*wings?|पंख.*चिपक)", story_ref, re.IGNORECASE)
            )
            beak_stuck_in_anim = bool(
                re.search(r"(stuck in.*(mouth|beak)|jammed.*(mouth|beak)|fruit stuck in)", vid_p, re.IGNORECASE)
            )
            wings_stuck_in_anim = bool(
                re.search(r"(wings?.*(stuck|glued)|glued.*wings?|feathers.*stuck)", vid_p, re.IGNORECASE)
            )
            if wings_stuck_expected and beak_stuck_in_anim and not wings_stuck_in_anim:
                anim_score = max(0, anim_score - 6)
                critical_errors.append(
                    f"Scene {idx} animation contradicts story/image: story specifies wings stuck in sticky juice, "
                    "but video_prompt describes the fruit stuck in Kallu's mouth/beak."
                )
                recommendations.append(
                    QcCorrectionRecommendation(
                        scene_index=idx,
                        problem="Animation contradicts story/image physics (wings vs. beak)",
                        reason="Story & image specify sticky juice gluing Kallu's wings, whereas video_prompt animates the fruit stuck in his beak/mouth.",
                        suggested_correction="Update Scene animation to show Kallu's wings glued by sticky juice while he spins/struggles.",
                        regeneration_recommended=True,
                    )
                )

        # --- F. Timing & Pacing (10 pts) ---
        timing_score = 10
        total_dur = 0
        for idx, sc in enumerate(scenes, start=1):
            dur = sc.get("duration_seconds")
            if dur is None or int(dur) < 1:
                timing_score = 0
                critical_errors.append(f"Scene {idx} has missing or invalid duration_seconds: {dur}")
            else:
                total_dur += int(dur)

        drift = total_dur - handoff_model.target_duration_seconds
        if abs(drift) > 2:
            timing_score = max(0, timing_score - 6)
            critical_errors.append(
                f"Total duration {total_dur}s drifts by {drift:+d}s from target {handoff_model.target_duration_seconds}s (tolerance +/-2s)."
            )
            recommendations.append(
                QcCorrectionRecommendation(
                    scene_index=None,
                    problem=f"Timing drift of {drift:+d}s",
                    reason=f"Target is {handoff_model.target_duration_seconds}s, sum is {total_dur}s.",
                    suggested_correction="Adjust scene durations so total equals target duration.",
                    regeneration_recommended=False,
                )
            )
        elif drift != 0:
            timing_score = max(0, timing_score - 1)
            warnings.append(f"Minor timing drift of {drift:+d}s from target {handoff_model.target_duration_seconds}s.")

        # --- G. Story Continuity (10 pts) ---
        cont_score = 10
        if scenes:
            last_phase = _phase_str(scenes[-1].get("story_phase", ""))
            if last_phase != "REVEAL":
                cont_score = max(0, cont_score - 5)
                critical_errors.append("Final scene is not REVEAL; story hook lacks payoff.")
            last_dlgs = scenes[-1].get("dialogues") or []
            if not last_dlgs and not str(scenes[-1].get("narration_text", "")).strip():
                cont_score = max(0, cont_score - 3)
                warnings.append("Final REVEAL scene has no dialogue or narration payoff.")

        categories = [
            QcCategoryScore(category="Story Structure", score=struct_score, max_score=20, notes="6-phase order & completeness"),
            QcCategoryScore(category="Character Consistency", score=char_score, max_score=15, notes="Valid IDs & visibility locking"),
            QcCategoryScore(category="Object Continuity", score=obj_score, max_score=15, notes="Valid IDs & physical rules"),
            QcCategoryScore(category="Image Prompt Quality", score=img_score, max_score=15, notes="Prompt & negative prompt completeness"),
            QcCategoryScore(category="Animation Prompt Quality", score=anim_score, max_score=15, notes="Poses, timing & physics alignment"),
            QcCategoryScore(category="Timing & Pacing", score=timing_score, max_score=10, notes=f"Drift: {drift:+d}s"),
            QcCategoryScore(category="Story Continuity", score=cont_score, max_score=10, notes="Cause-effect & final hook payoff"),
        ]
        overall_score = sum(c.score for c in categories)

        # Critical failures ALWAYS force FAIL regardless of score
        qc_status = "FAIL" if (critical_errors or overall_score < 70) else "PASS"

        return FinalQcReport(
            qc_status=qc_status,
            overall_score=overall_score,
            category_scores=categories,
            critical_errors=critical_errors,
            warnings=warnings,
            correction_recommendations=recommendations,
            timing_drift_seconds=drift,
            source="deterministic",
        )

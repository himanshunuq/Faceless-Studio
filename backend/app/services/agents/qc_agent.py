import re
from app.schemas import (
    FinalQcReport,
    QcCategoryScore,
    QcChecklistItem,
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

        # --- 10-Point Locked Production Checklist ---
        checklist: list[QcChecklistItem] = []

        # 1. Total duration 55-60s (or within target if legacy test < 55s)
        dur_ok = (55 <= total_dur <= 60) if handoff_model.target_duration_seconds >= 55 else (abs(drift) <= 2)
        checklist.append(
            QcChecklistItem(
                key="total_duration_55_60",
                label="Total duration 55-60 seconds",
                passed=dur_ok,
                reason="" if dur_ok else f"Total duration is {total_dur}s (expected 55-60s).",
                target_agent="" if dur_ok else "storyboard",
            )
        )

        # 2. Every scene has dialogue_hindi
        missing_dlg_scenes = [
            idx for idx, sc in enumerate(scenes, start=1)
            if not str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip()
        ]
        checklist.append(
            QcChecklistItem(
                key="dialogue_hindi_present",
                label="Every scene has dialogue_hindi",
                passed=len(missing_dlg_scenes) == 0,
                reason="" if not missing_dlg_scenes else f"Missing dialogue_hindi in scenes: {missing_dlg_scenes}",
                failed_scenes=missing_dlg_scenes,
                target_agent="storyboard" if missing_dlg_scenes else "",
            )
        )

        # 3. Audio completed & audio duration <= scene duration
        audio_bad_scenes: list[int] = []
        audio_checked = any(sc.get("audio_status") for sc in scenes)
        for idx, sc in enumerate(scenes, start=1):
            a_stat = str(sc.get("audio_status") or "").lower()
            a_dur = float(sc.get("audio_duration_seconds") or 0.0)
            s_dur = float(sc.get("duration_seconds") or 7)
            if a_stat in ("failed", "qc_failed") or (a_dur > s_dur + 0.25):
                audio_bad_scenes.append(idx)
            elif audio_checked and a_stat != "completed":
                audio_bad_scenes.append(idx)
        checklist.append(
            QcChecklistItem(
                key="audio_completed_and_fit",
                label="Audio completed and within scene duration",
                passed=len(audio_bad_scenes) == 0,
                reason=(
                    ""
                    if not audio_bad_scenes
                    else f"Audio missing/failed or exceeds scene duration in scenes: {audio_bad_scenes}"
                ),
                failed_scenes=audio_bad_scenes,
                target_agent="audio" if audio_bad_scenes else "",
            )
        )
        if audio_bad_scenes:
            for s_idx in audio_bad_scenes:
                recommendations.append(
                    QcCorrectionRecommendation(
                        scene_index=s_idx,
                        target_agent="audio",
                        problem=f"Scene {s_idx} audio incomplete or exceeds duration",
                        reason="Hindi TTS audio must complete and fit within scene duration.",
                        suggested_correction=f"Regenerate Hindi audio for Scene {s_idx} only.",
                        regeneration_recommended=True,
                    )
                )

        # 4. Character consistency (canonical features + ref sheet match)
        char_fail_scenes = [
            rec.scene_index for rec in recommendations
            if rec.scene_index is not None and "character" in rec.problem.lower()
        ]
        checklist.append(
            QcChecklistItem(
                key="character_consistency",
                label="Character consistency with reference sheet",
                passed=len(char_fail_scenes) == 0 and char_score >= 12,
                reason="" if not char_fail_scenes else f"Character consistency issue in scenes: {char_fail_scenes}",
                failed_scenes=char_fail_scenes,
                target_agent="agent4" if char_fail_scenes else "",
            )
        )

        # 5. Character movement in every scene (not zoom-only)
        zoom_only_scenes = [
            idx for idx, sc in enumerate(scenes, start=1)
            if "zoom" in str(sc.get("video_prompt", "")).lower()
            and "character motion" not in str(sc.get("video_prompt", "")).lower()
            and "animation" not in str(sc.get("video_prompt", "")).lower()
        ]
        checklist.append(
            QcChecklistItem(
                key="character_movement_not_zoom_only",
                label="Natural character movement (not zoom-only)",
                passed=len(zoom_only_scenes) == 0,
                reason="" if not zoom_only_scenes else f"Zoom-only motion detected in scenes: {zoom_only_scenes}",
                failed_scenes=zoom_only_scenes,
                target_agent="agent5" if zoom_only_scenes else "",
            )
        )

        # 6. Mouth sync line in video prompts
        mouth_fail_scenes: list[int] = []
        for idx, sc in enumerate(scenes, start=1):
            vp = str(sc.get("video_prompt", "")).lower()
            if vp and ("mouth moves in sync" not in vp and "mouth closed" not in vp):
                mouth_fail_scenes.append(idx)
        checklist.append(
            QcChecklistItem(
                key="mouth_sync_prompt",
                label="Mouth sync / closed-mouth rule in video prompts",
                passed=len(mouth_fail_scenes) == 0,
                reason="" if not mouth_fail_scenes else f"Missing mouth-sync/closed-mouth directive in scenes: {mouth_fail_scenes}",
                failed_scenes=mouth_fail_scenes,
                target_agent="agent5" if mouth_fail_scenes else "",
            )
        )

        # 7. No duplicate/repeated dialogue or consecutive identical scenes
        dup_scenes: list[int] = []
        seen_dialogue: dict[str, int] = {}
        for idx, sc in enumerate(scenes, start=1):
            dlg_key = re.sub(
                r"\s+",
                " ",
                str(sc.get("dialogue_hindi") or sc.get("narration_text") or "").strip().rstrip("।.!? "),
            ).lower()
            if dlg_key and dlg_key in seen_dialogue:
                dup_scenes.append(idx)
                critical_errors.append(
                    f"Scene {idx} repeats the exact narration/dialogue line from Scene {seen_dialogue[dlg_key]}."
                )
            elif dlg_key:
                seen_dialogue[dlg_key] = idx
            if idx > 1:
                prev_sc = scenes[idx - 2]
                if (
                    str(prev_sc.get("camera_angle", "")).strip() == str(sc.get("camera_angle", "")).strip()
                    and str(prev_sc.get("character_actions", "")).strip() == str(sc.get("character_actions", "")).strip()
                    and str(prev_sc.get("dialogue_hindi", "")).strip() == str(sc.get("dialogue_hindi", "")).strip()
                    and idx not in dup_scenes
                ):
                    dup_scenes.append(idx)
        checklist.append(
            QcChecklistItem(
                key="no_consecutive_identical_scenes",
                label="No duplicate dialogue or consecutive identical scenes",
                passed=len(dup_scenes) == 0,
                reason="" if not dup_scenes else f"Duplicate dialogue or identical scenes: {dup_scenes}",
                failed_scenes=dup_scenes,
                target_agent="storyboard" if dup_scenes else "",
            )
        )

        # 8. Hook in first scene, seekh in last scene
        hook_seekh_ok = True
        if scenes:
            first_ph = _phase_str(scenes[0].get("story_phase", ""))
            last_ph = _phase_str(scenes[-1].get("story_phase", ""))
            hook_seekh_ok = (first_ph == "DECLARE") and (last_ph == "REVEAL")
        checklist.append(
            QcChecklistItem(
                key="hook_first_seekh_last",
                label="Hook in first scene, seekh in last scene",
                passed=hook_seekh_ok,
                reason="" if hook_seekh_ok else "First scene must be hook (DECLARE) and last scene seekh (REVEAL).",
                target_agent="" if hook_seekh_ok else "storyboard",
            )
        )

        # 9. No watermark/garbled text in negative prompts
        wm_fail_scenes = [
            idx for idx, sc in enumerate(scenes, start=1)
            if "watermark" not in str(sc.get("negative_prompt", "")).lower()
        ]
        checklist.append(
            QcChecklistItem(
                key="no_watermark_or_garbled_text",
                label="Watermark & garbled text exclusions active",
                passed=len(wm_fail_scenes) == 0,
                reason="" if not wm_fail_scenes else f"Missing watermark exclusion in scenes: {wm_fail_scenes}",
                failed_scenes=wm_fail_scenes,
                target_agent="agent4" if wm_fail_scenes else "",
            )
        )

        # 10. Music level below dialogue (bgm_volume <= 0.25)
        bgm_vol = float(scenes[0].get("bgm_volume", 0.18)) if scenes else 0.18
        bgm_ok = bgm_vol <= 0.25
        checklist.append(
            QcChecklistItem(
                key="music_ducked_below_dialogue",
                label="Background music level below dialogue",
                passed=bgm_ok,
                reason="" if bgm_ok else f"BGM volume {bgm_vol} is too loud (must be <= 0.25).",
                target_agent="" if bgm_ok else "audio",
            )
        )

        # Re-evaluate final status after checklist critical errors (e.g. duplicate dialogue)
        if critical_errors or overall_score < 70:
            qc_status = "FAIL"

        return FinalQcReport(
            qc_status=qc_status,
            overall_score=overall_score,
            category_scores=categories,
            checklist=checklist,
            critical_errors=critical_errors,
            warnings=warnings,
            correction_recommendations=recommendations,
            timing_drift_seconds=drift,
            source="deterministic",
        )

    def evaluate_generated_media(
        self,
        scenes: list[dict],
        video_paths: list,
        audio_paths: list | None = None,
    ) -> FinalQcReport:
        """
        Real media file QC (Agent 6): checks generated MP4 clips and audio files on disk
        for distinct start frames, resolution/sample-rate consistency, silence/frozen edges,
        and first-vs-last frame motion/object consistency. Never auto-regenerates.
        """
        import json as _json
        from pathlib import Path
        import shutil
        import subprocess
        import tempfile
        from app.services.video_generation.image_hash import compute_dhash_from_file, hamming_distance

        ffmpeg_bin = shutil.which("ffmpeg")
        ffprobe_bin = shutil.which("ffprobe")
        critical_errors: list[str] = []
        warnings: list[str] = []
        recommendations: list[QcCorrectionRecommendation] = []
        checklist: list[QcChecklistItem] = []

        first_frame_hashes: list[tuple[int, int]] = []
        resolutions: set[str] = set()
        sample_rates: set[str] = set()
        dup_start_scenes: list[int] = []
        static_scenes: list[int] = []
        silence_scenes: list[int] = []
        sr_mismatch_scenes: list[int] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            for idx, vp in enumerate(video_paths, start=1):
                p = Path(vp)
                if not p.is_file():
                    critical_errors.append(f"Scene {idx} video file missing: {p}")
                    recommendations.append(
                        QcCorrectionRecommendation(
                            scene_index=idx,
                            target_agent="agent5",
                            problem="Missing generated video file",
                            reason=f"Expected video at {p}",
                            suggested_correction=f"Download or regenerate Scene {idx} video.",
                            regeneration_recommended=False,
                        )
                    )
                    continue

                if ffprobe_bin:
                    pr = subprocess.run(
                        [
                            ffprobe_bin, "-v", "error",
                            "-show_entries", "stream=codec_type,width,height,sample_rate",
                            "-of", "json", str(p),
                        ],
                        capture_output=True, text=True, check=False,
                    )
                    if pr.returncode == 0:
                        info = _json.loads(pr.stdout or "{}")
                        streams = info.get("streams") or []
                        v_st = next((s for s in streams if s.get("codec_type") == "video"), {})
                        a_st = next((s for s in streams if s.get("codec_type") == "audio"), {})
                        if v_st.get("width") and v_st.get("height"):
                            resolutions.add(f"{v_st['width']}x{v_st['height']}")
                        if a_st.get("sample_rate"):
                            sr = str(a_st["sample_rate"])
                            if sample_rates and sr not in sample_rates:
                                sr_mismatch_scenes.append(idx)
                            sample_rates.add(sr)

                if ffmpeg_bin:
                    f_first = tmp / f"s{idx}_first.png"
                    f_last = tmp / f"s{idx}_last.png"
                    subprocess.run([ffmpeg_bin, "-v", "error", "-y", "-i", str(p), "-vframes", "1", str(f_first)], check=False)
                    subprocess.run([ffmpeg_bin, "-v", "error", "-y", "-sseof", "-0.2", "-i", str(p), "-vframes", "1", str(f_last)], check=False)

                    dh1 = compute_dhash_from_file(f_first) if f_first.is_file() else None
                    dh2 = compute_dhash_from_file(f_last) if f_last.is_file() else None
                    if dh1 is not None:
                        for prev_idx, prev_dh in first_frame_hashes:
                            if hamming_distance(dh1, prev_dh) <= 4:
                                dup_start_scenes.append(idx)
                                break
                        first_frame_hashes.append((idx, dh1))
                    if dh1 is not None and dh2 is not None and hamming_distance(dh1, dh2) == 0:
                        static_scenes.append(idx)

                    sil = subprocess.run(
                        [ffmpeg_bin, "-v", "info", "-i", str(p), "-af", "silencedetect=noise=-45dB:d=3.0", "-f", "null", "-"],
                        capture_output=True, text=True, check=False,
                    )
                    if "silence_duration" in (sil.stderr or ""):
                        silence_scenes.append(idx)

        if dup_start_scenes:
            critical_errors.append(f"Duplicate/identical start frames in scenes: {dup_start_scenes}")
            for s_idx in dup_start_scenes:
                recommendations.append(
                    QcCorrectionRecommendation(
                        scene_index=s_idx,
                        target_agent="agent5",
                        problem=f"Scene {s_idx} start frame matches an earlier clip",
                        reason="Google Flow reused a previous Start frame thumbnail.",
                        suggested_correction=f"Re-upload Scene {s_idx} image and verify Start thumbnail before Generate.",
                        regeneration_recommended=True,
                    )
                )

        if len(resolutions) > 1 or sr_mismatch_scenes:
            warnings.append(f"Media format variance detected: resolutions={sorted(resolutions)}, sample_rates={sorted(sample_rates)}")

        if static_scenes:
            warnings.append(f"Static/unanimated clips detected (first==last frame) in scenes: {static_scenes}")

        checklist.extend([
            QcChecklistItem(
                key="media_distinct_start_frames",
                label="Distinct start frames across all clips",
                passed=len(dup_start_scenes) == 0,
                reason="" if not dup_start_scenes else f"Duplicate start frames in scenes: {dup_start_scenes}",
                failed_scenes=dup_start_scenes,
                target_agent="agent5" if dup_start_scenes else "",
            ),
            QcChecklistItem(
                key="media_format_consistency",
                label="Consistent video resolution and audio sample rate",
                passed=(len(resolutions) <= 1 and len(sr_mismatch_scenes) == 0),
                reason="" if (len(resolutions) <= 1 and not sr_mismatch_scenes) else f"Sample rate/resolution mismatch in scenes: {sr_mismatch_scenes}",
                failed_scenes=sr_mismatch_scenes,
                target_agent="agent5" if sr_mismatch_scenes else "",
            ),
            QcChecklistItem(
                key="media_no_frozen_or_silent_clips",
                label="No frozen static clips or long dead silence",
                passed=(len(static_scenes) == 0 and len(silence_scenes) == 0),
                reason="" if (not static_scenes and not silence_scenes) else f"Static={static_scenes}, Silence={silence_scenes}",
                failed_scenes=sorted(set(static_scenes + silence_scenes)),
                target_agent="agent5" if (static_scenes or silence_scenes) else "",
            ),
        ])

        score = 100 - 25 * len(dup_start_scenes) - 10 * len(sr_mismatch_scenes) - 10 * len(static_scenes)
        score = max(0, score)
        qc_status = "FAIL" if (critical_errors or score < 70) else "PASS"
        return FinalQcReport(
            qc_status=qc_status,
            overall_score=score,
            category_scores=[
                QcCategoryScore(category="Real Media Verification", score=score, max_score=100, notes=f"res={sorted(resolutions)}, sr={sorted(sample_rates)}")
            ],
            checklist=checklist,
            critical_errors=critical_errors,
            warnings=warnings,
            correction_recommendations=recommendations,
            timing_drift_seconds=0,
            source="media_probe",
        )

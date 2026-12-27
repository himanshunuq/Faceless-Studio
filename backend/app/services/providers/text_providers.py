import json
import re
import httpx

from app.config import settings
from app.schemas import StoryPhase, TopicIdea
from app.services.providers.base import ProviderCapability, TextGenerationProvider


def _extract_json_block(raw: str) -> dict | list | None:
    """Extract JSON from a model response that may include markdown fences."""
    cleaned = raw.strip()
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()
    try:
        return json.loads(cleaned, strict=False)
    except json.JSONDecodeError:
        return None


class ManualTemplateTextProvider(TextGenerationProvider):
    """Zero-cost fallback provider that builds structured prompts and 6-phase scaffolds."""

    def capability(self) -> ProviderCapability:
        return ProviderCapability(
            name="manual_template",
            has_official_api=False,
            auth_method="None (local deterministic scaffold + copyable prompts)",
            free_tier_notes="100% free; pair with Gemini/ChatGPT web UI if you want custom rewrites.",
            manual_fallback_required=True,
        )

    async def generate_text(self, prompt: str) -> str:
        return prompt


class GeminiTextProvider(TextGenerationProvider):
    """Official Google Gemini API via REST (requires GEMINI_API_KEY)."""

    def capability(self) -> ProviderCapability:
        return ProviderCapability(
            name="gemini",
            has_official_api=True,
            auth_method="API Key (GEMINI_API_KEY env var)",
            free_tier_notes="Google AI Studio offers a rate-limited free tier; check quota limits.",
            manual_fallback_required=False,
        )

    async def generate_text(self, prompt: str) -> str:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{settings.gemini_model}:generateContent?key={settings.gemini_api_key}"
        )
        payload = {"contents": [{"parts": [{"text": prompt}]}]}
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]


class OpenAICompatibleTextProvider(TextGenerationProvider):
    """OpenAI or Groq chat completions provider via REST."""

    def __init__(self, name: str, base_url: str, api_key: str, model: str) -> None:
        self._name = name
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model

    def capability(self) -> ProviderCapability:
        return ProviderCapability(
            name=self._name,
            has_official_api=True,
            auth_method=f"Bearer API Key ({self._name.upper()}_API_KEY env var)",
            free_tier_notes="Subject to provider rate limits and free-tier token quotas.",
            manual_fallback_required=False,
        )

    async def generate_text(self, prompt: str) -> str:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
        }
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(f"{self._base_url}/chat/completions", headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        return data["choices"][0]["message"]["content"]


def get_active_text_provider() -> tuple[TextGenerationProvider, bool, str]:
    """Return (provider_instance, api_configured, note)."""
    choice = settings.ai_text_provider.lower().strip()
    if choice == "gemini" and settings.gemini_api_key:
        return (
            GeminiTextProvider(),
            True,
            "Using official Gemini API (GEMINI_API_KEY). Subject to Google AI Studio free-tier rate limits.",
        )
    if choice == "openai" and settings.openai_api_key:
        return (
            OpenAICompatibleTextProvider("openai", "https://api.openai.com/v1", settings.openai_api_key, "gpt-4o-mini"),
            True,
            "Using official OpenAI API (OPENAI_API_KEY).",
        )
    if choice == "groq" and settings.groq_api_key:
        return (
            OpenAICompatibleTextProvider(
                "groq", "https://api.groq.com/openai/v1", settings.groq_api_key, "llama-3.3-70b-versatile"
            ),
            True,
            "Using official Groq API (GROQ_API_KEY). Subject to Groq free-tier rate limits.",
        )
    return (
        ManualTemplateTextProvider(),
        False,
        "No AI API key active. Using zero-cost Local Scaffold + Copyable Prompt mode (no fake automation).",
    )


def build_topic_prompt(niche: str, language: str, platform_target: str, count: int) -> str:
    return (
        f"Generate {count} viral faceless YouTube Shorts (9:16, 55-60s) topic ideas for {platform_target} "
        f"in pure Hindi (Devanagari script, NO Bhojpuri) for the niche: '{niche}'.\n"
        "Rule: Each hook_line MUST be punchy and speakable in a single breath (max 12-15 Hindi words).\n"
        "Return strict JSON array of objects with keys: title, title_draft, hook_question, hook_line, seekh, angle, suggested_phases "
        "(subset of DECLARE, ASSESSMENT, ISOLATE, PROCESS, BUILD, REVEAL)."
    )


def fallback_topic_ideas(niche: str, language: str, count: int) -> list[TopicIdea]:
    is_hindi = language.startswith("hi")
    templates = [
        (
            f"{niche}: असली विज्ञान जो कोई नहीं बताता" if is_hindi else f"The Hidden Science Behind {niche}",
            f"क्या आपने कभी सोचा है कि {niche} असल में अंदर से कैसे काम करता है?" if is_hindi else f"Have you ever wondered how {niche} actually works inside?",
            f"एक सेकंड रुकिए—{niche} का ये राज़ आपको हैरान कर देगा!" if is_hindi else f"Wait—this hidden secret of {niche} will shock you!",
            f"सही जानकारी और समझदारी हमेशा नुकसान से बचाती है।" if is_hindi else "True knowledge always protects us.",
            "Curiosity gap + visual X-ray cutaway breakdown",
            [StoryPhase.DECLARE, StoryPhase.ASSESSMENT, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.REVEAL],
        ),
        (
            f"{niche} की 3 सबसे बड़ी गलतियाँ" if is_hindi else f"3 Common Myths About {niche}",
            f"90% लोग {niche} के बारे में यह एक बात गलत समझते हैं!" if is_hindi else f"90% of people get this one thing wrong about {niche}!",
            f"90% लोग {niche} में यही गलती हर रोज़ दोहराते हैं!" if is_hindi else f"90% of people repeat this mistake with {niche}!",
            "बिना सोचे-समझे की गई गलती भारी पड़ सकती है।" if is_hindi else "Acting without thinking leads to trouble.",
            "Myth-busting with fast visual contrast",
            [StoryPhase.DECLARE, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.REVEAL],
        ),
        (
            f"60 सेकंड में {niche} का पूरा सच" if is_hindi else f"{niche} Explained in 56 Seconds",
            f"सिर्फ 56 सेकंड में समझिए {niche} का पूरा सिस्टम!" if is_hindi else f"Understand the entire {niche} mechanism in 56 seconds!",
            f"सिर्फ एक मिनट में {niche} का पूरा सच जान लीजिए!" if is_hindi else f"See the complete truth of {niche} in under a minute!",
            "धैर्य और ध्यान से हर काम आसान हो जाता है।" if is_hindi else "Patience and focus make everything clear.",
            "Step-by-step transformation",
            [StoryPhase.DECLARE, StoryPhase.ASSESSMENT, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.BUILD, StoryPhase.REVEAL],
        ),
        (
            f"अगर {niche} न हो तो क्या होगा?" if is_hindi else f"What Happens If {niche} Stops Working?",
            f"सोचिए अगर आज {niche} अचानक बंद हो जाए तो क्या होगा?" if is_hindi else f"What would happen if {niche} suddenly disappeared today?",
            f"सोचिए, अगर आज {niche} अचानक गायब हो जाए तो?" if is_hindi else f"Imagine if {niche} vanished today!",
            "छोटी चीज़ों की कद्र समय रहते करनी चाहिए।" if is_hindi else "Value important things before it is too late.",
            "What-if scenario + chain reaction",
            [StoryPhase.DECLARE, StoryPhase.ASSESSMENT, StoryPhase.BUILD, StoryPhase.REVEAL],
        ),
        (
            f"{niche} के पीछे का स्मार्ट डिज़ाइन" if is_hindi else f"Why {niche} Is Designed This Way",
            f"क्या आपने नोटिस किया कि {niche} में यह खास हिस्सा क्यों होता है?" if is_hindi else f"Did you notice why {niche} has this hidden detail?",
            f"क्या आपने कभी {niche} का ये छुपा हिस्सा देखा है?" if is_hindi else f"Have you noticed this hidden detail in {niche}?",
            "हर छोटे डिज़ाइन के पीछे एक बड़ी वजह होती है।" if is_hindi else "Every smart design has a clear purpose.",
            "Micro-detail engineering reveal",
            [StoryPhase.DECLARE, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.REVEAL],
        ),
    ]
    ideas: list[TopicIdea] = []
    for idx in range(min(count, len(templates))):
        t, h, hook_line, seekh, a, phases = templates[idx]
        ideas.append(
            TopicIdea(
                title=t,
                title_draft=t,
                hook_question=h,
                hook_line=hook_line,
                seekh=seekh,
                angle=a,
                suggested_phases=phases,
            )
        )
    return ideas


def _is_tuntun_story_topic(text: str) -> bool:
    low = (text or "").lower()
    return any(tok in low for tok in ("tuntun", "टुनटुन", "chidiya", "चिड़िया", "kauwa", "कौवा", "bird", "crow"))


def build_script_prompt(
    topic: str,
    language: str,
    tone: str,
    duration_seconds: int,
    custom: str,
    topic_title: str = "",
    topic_angle: str = "",
    suggested_phases: list[str] | None = None,
) -> str:
    phases_str = ", ".join(suggested_phases) if suggested_phases else "DECLARE, ASSESSMENT, ISOLATE, PROCESS, BUILD, REVEAL"
    is_story = _is_tuntun_story_topic(f"{topic} {topic_title} {topic_angle}")
    style_guidance = (
        "- Write a genuine, engaging family-friendly cartoon/moral story in pure spoken Hindi (Devanagari only, ZERO Bhojpuri).\n"
        "- Target duration: 55-60 seconds (56s = 8 scenes x 7s for moral story; 60s = 10 scenes x 6s for comedy episode).\n"
        "- Use Devanagari script for all character names in Hindi scripts (e.g., टुनटुन, कालू कौवा, बबलू बंदर).\n"
        "- Scene 1 MUST start with a strong 2-second visual + spoken hook (`hook_line`).\n"
        "- Final scene MUST deliver the clear moral (`seekh`) plus a natural Hindi subscribe line.\n"
        "- Danger/tension MUST be visible on screen in `visual_description`, not only in words.\n"
        "- Every scene/phase MUST have an exact `dialogue_hindi` (max 15-18 Hindi words for a 7s scene), `speaker`, `phase` (hook/setup/escalation/payoff/seekh), `emotion`, and `sound_effect`.\n"
        "- Follow clear cause-effect across all 6 labeled phases with NO character teleportation.\n"
        if is_story
        else f"- Stay 100% focused on the exact topic '{topic_title or topic}'. Do NOT invent unrelated birds, crows, or forest stories.\n"
        "- Write pure Hindi (NO Bhojpuri) spoken narration & exact `dialogue_hindi` (max 15-18 Hindi words per 7s scene) for every phase.\n"
        "- Scene 1 MUST have a strong hook (`hook_line`) and final scene MUST have a clear takeaway (`seekh`) + subscribe line.\n"
        "- Define visual subjects/objects in `objects` and `characters` that genuinely belong to this exact topic.\n"
    )
    return (
        f"Write a {duration_seconds}-second faceless YouTube Shorts (9:16) script in pure Hindi (language='{language}', tone={tone}).\n"
        f"Topic Title: {topic_title or topic}\n"
        f"Hook Question: {topic}\n"
        f"Concept / Angle: {topic_angle or 'Engaging visual short'}\n"
        f"Required 6 Phases: {phases_str}\n"
        "Requirements:\n"
        f"{style_guidance}"
        "- SEO metadata MUST be in Hindi and match the actual topic.\n"
        f"Extra instructions: {custom or 'None'}.\n"
        "Return strict JSON object with keys:\n"
        "  story_title (string), hook_line (string), seekh (string), target_duration_seconds (int, 55-60), language ('hindi'), aspect_ratio ('9:16'),\n"
        "  phases (array of 6 objects in exact order DECLARE, ASSESSMENT, ISOLATE, PROCESS, BUILD, REVEAL; each with: phase_name, phase (hook|setup|escalation|payoff|seekh), narration, dialogue_hindi, speaker, emotion, sound_effect, dialogues (array of {speaker, line}), duration_seconds (int), visual_description, story_purpose),\n"
        "  characters (array of {character_id, name, visual_appearance, personality, distinguishing_features}),\n"
        "  objects (array of {object_id, name, size, shape, color, texture, visual_appearance, transformation_rules}),\n"
        "  seo_title, seo_description, hashtags, tags."
    )


def fallback_story_script_payload(
    title: str,
    hook_question: str,
    angle: str,
    language: str,
    target_duration_seconds: int = 56,
) -> dict:
    """Topic-aware fallback when Gemini fails; supports 56s (8x7s) / 60s (10x6s) Hindi Shorts."""
    is_tuntun = _is_tuntun_story_topic(f"{title} {hook_question} {angle}")
    dur = int(target_duration_seconds or 56)
    # Allocate phase durations summing exactly to dur
    if dur == 56:
        p_durs = [7, 7, 7, 14, 7, 14]
    elif dur == 60:
        p_durs = [6, 12, 6, 12, 12, 12]
    else:
        base = max(3, dur // 6)
        rem = dur - base * 6
        p_durs = [base + (1 if i < rem else 0) for i in range(6)]

    hook_line = hook_question.strip() or f"{title} का ये राज़ आपको चौंका देगा!"
    seekh_line = (
        "लालच और जल्दबाज़ी हमेशा मुसीबत लाती है, समझदारी से ही जीत होती है! ऐसे ही मज़ेदार कहानियों के लिए सब्सक्राइब करें।"
        if is_tuntun
        else f"यही था {title or 'इस विषय'} का पूरा सच! ऐसे और मज़ेदार एक्सप्लेनर वीडियो के लिए सब्सक्राइब करें।"
    )

    if language.startswith("hi") and not is_tuntun:
        clean_title = (title or hook_question or "Topic").strip()
        phases = [
            {
                "phase_name": "DECLARE",
                "narration": f"{hook_line} आइए देखते हैं {clean_title} के पीछे का असली सच।",
                "dialogues": [],
                "duration_seconds": p_durs[0],
                "visual_description": f"Dramatic vertical 9:16 opening hook showcasing {clean_title} with high-contrast danger/curiosity cue in crisp studio lighting.",
                "story_purpose": "Opening curiosity hook",
            },
            {
                "phase_name": "ASSESSMENT",
                "narration": f"सबसे पहले {clean_title} के शुरुआती हिस्से को पास से देखिए जहाँ सारा खेल शुरू होता है।",
                "dialogues": [],
                "duration_seconds": p_durs[1],
                "visual_description": f"Close-up inspection of raw materials and initial stage of {clean_title}.",
                "story_purpose": "Establish core ingredients/elements",
            },
            {
                "phase_name": "ISOLATE",
                "narration": f"यहीं पर सबसे ज़रूरी मोड़ आता है—{clean_title} के मुख्य हिस्से को अलग किया जाता है।",
                "dialogues": [],
                "duration_seconds": p_durs[2],
                "visual_description": f"Isolated macro view of key transformation step in {clean_title}.",
                "story_purpose": "Highlight critical step",
            },
            {
                "phase_name": "PROCESS",
                "narration": f"अब तेज़ बदलाव और दबाव से {clean_title} के अंदर असली प्रक्रिया शुरू होती है।",
                "dialogues": [],
                "duration_seconds": p_durs[3],
                "visual_description": f"Dynamic transformation sequence showing visible tension and active motion in {clean_title}.",
                "story_purpose": "Core transformation process",
            },
            {
                "phase_name": "BUILD",
                "narration": f"धीरे-धीरे सारे हिस्से जुड़कर {clean_title} का पूरा रूप लेने लगते हैं।",
                "dialogues": [],
                "duration_seconds": p_durs[4],
                "visual_description": f"Building anticipation as {clean_title} takes its polished final form.",
                "story_purpose": "Build toward final result",
            },
            {
                "phase_name": "REVEAL",
                "narration": f"और ऐसे तैयार होता है शानदार {clean_title}! {seekh_line}",
                "dialogues": [],
                "duration_seconds": p_durs[5],
                "visual_description": f"Final hero reveal of {clean_title} in rich cinematic lighting, 9:16 vertical.",
                "story_purpose": "Final reveal payoff and seekh",
            },
        ]
        characters = [
            {
                "character_id": "presenter",
                "name": "Main presenter",
                "visual_appearance": "Clean cinematic hands and expressive visual focus matching the scene",
                "personality": "Clear, curious, engaging",
                "distinguishing_features": "Consistent warm studio lighting",
            }
        ]
        objects = [
            {
                "object_id": "main_subject",
                "name": "Primary scene object",
                "size": "Center-frame hero scale",
                "shape": "Authentic to scene",
                "color": "Rich natural tones",
                "texture": "Detailed high-resolution surface",
                "visual_appearance": "Authentic detailed physical prop in natural lighting",
                "transformation_rules": "Progresses naturally across consecutive scenes",
            }
        ]
        script_text = "\n".join(f"[{p['phase_name']}] {p['narration']}" for p in phases)
        return {
            "script_text": script_text,
            "seo_title": f"{clean_title} | #Shorts",
            "seo_description": f"{clean_title} — {hook_line}",
            "hashtags": "#Shorts #HindiFacts #HindiKahani",
            "tags": f"{clean_title}, hindi shorts, explained",
            "handoff": {
                "story_title": clean_title,
                "hook_line": hook_line,
                "seekh": seekh_line,
                "target_duration_seconds": sum(p["duration_seconds"] for p in phases),
                "language": language,
                "aspect_ratio": "9:16",
                "phases": phases,
                "characters": characters,
                "objects": objects,
            },
        }
    if language.startswith("hi"):
        phases = [
            {
                "phase_name": "DECLARE",
                "narration": f"क्या जंगल में मिला ये सुनहरा अंडा असली सोना है?",
                "dialogues": [],
                "duration_seconds": p_durs[0],
                "visual_description": "TunTun peeks behind green forest bushes as a warm golden glow lights up her face, with a shadowy crow silhouette watching from above.",
                "story_purpose": "Opening curiosity hook and visible danger",
            },
            {
                "phase_name": "ASSESSMENT",
                "narration": "टुनटुन ने पास से देखा—ये भारी था और इससे मीठी खुशबू आ रही थी।",
                "dialogues": [],
                "duration_seconds": p_durs[1],
                "visual_description": "Close-up of a lemon-sized, orange-gold textured object glistening with dew while TunTun inspects it.",
                "story_purpose": "Establish object identity and subtle fruit clues",
            },
            {
                "phase_name": "ISOLATE",
                "narration": "पेड़ से कालू कौवा देख रहा था, मौका मिलते ही उसने झपट्टा मारा!",
                "dialogues": [{"speaker": "कालू कौवा", "line": "वाह! आज तो मेरी लॉटरी लग गई!"}],
                "duration_seconds": p_durs[2],
                "visual_description": "Kallu Crow swoops down from a high branch and snatches the golden object with a greedy grin.",
                "story_purpose": "Theft inciting incident and antagonist introduction",
            },
            {
                "phase_name": "PROCESS",
                "narration": "टुनटुन लौटी तो घोंसला खाली था! कालू के काले पंख देखकर उसने पीछा किया।",
                "dialogues": [],
                "duration_seconds": p_durs[3],
                "visual_description": "TunTun discovers her empty nest, spots fallen black feathers and sticky golden drops, and flies urgently after them.",
                "story_purpose": "Clue tracking and rising suspense",
            },
            {
                "phase_name": "BUILD",
                "narration": "तेज़ धूप में सुनहरी परत पिघली और चिपचिपे रस से कालू के पंख चिपक गए!",
                "dialogues": [],
                "duration_seconds": p_durs[4],
                "visual_description": "Direct sunlight melts the golden dew layer into sticky sweet juice that glues Kallu Crow's flapping wings in mid-air.",
                "story_purpose": "Visible danger, sunlight transformation and climax",
            },
            {
                "phase_name": "REVEAL",
                "narration": "कालू चक्कर खाकर गिरा और टुनटुन मुस्कुरा उठी।",
                "dialogues": [{"speaker": "टुनटुन", "line": "लालच का फल हमेशा भारी पड़ता है! ऐसी कहानियों के लिए सब्सक्राइब करें।"}],
                "duration_seconds": p_durs[5],
                "visual_description": "TunTun smiles warmly from a branch while Kallu Crow sits dizzy in sticky fruit juice.",
                "story_purpose": "Humorous payoff, moral seekh, and subscribe line",
            },
        ]
        characters = [
            {
                "character_id": "tuntun",
                "name": "टुनटुन",
                "visual_appearance": "Small, cute yellow-and-blue songbird with big expressive eyes and soft round wings",
                "personality": "Curious, brave, observant, and warm-hearted",
                "distinguishing_features": "Bright yellow chest, sky-blue head crest, expressive eyes",
            },
            {
                "character_id": "kallu_crow",
                "name": "कालू कौवा",
                "visual_appearance": "Sleek black crow with a large curved beak and mischievous wide eyes",
                "personality": "Greedy, overconfident, impulsive, comical",
                "distinguishing_features": "Glossy black feathers, crooked tail feather",
            },
        ]
        objects = [
            {
                "object_id": "golden_fruit",
                "name": "चमकीला सुनहरा जंगली फल",
                "size": "5 inches (large lemon-sized)",
                "shape": "Smooth oval egg-like shape",
                "color": "Warm orange-gold with glowing dew sheen",
                "texture": "Slightly rough outer rind coated in golden resinous dew",
                "visual_appearance": "Looks like a glowing golden egg in shade, emits subtle sweet aroma",
                "transformation_rules": "In direct morning sunlight, the golden dew/resin layer melts into sticky sweet fruit juice",
            }
        ]
        script_text = "\n".join(
            f"[{p['phase_name']}] {p['narration']}"
            + (" " + " ".join(f"{d['speaker']}: \"{d['line']}\"" for d in p["dialogues"]) if p["dialogues"] else "")
            for p in phases
        )
        return {
            "script_text": script_text,
            "seo_title": f"{title} | {hook_question} #TunTunToli",
            "seo_description": f"{title} — {angle} देखिए टुनटुन चिड़िया की यह प्यारी हिंदी कार्टून कहानी।",
            "hashtags": "#TunTunToli #HindiKahani #HindiCartoon #MoralStory",
            "tags": "tuntuntoli, hindi moral story, kids cartoon hindi, tuntun chidiya, kallu kauwa",
            "handoff": {
                "story_title": title,
                "hook_line": phases[0]["narration"],
                "seekh": seekh_line,
                "target_duration_seconds": sum(p["duration_seconds"] for p in phases),
                "language": language,
                "aspect_ratio": "9:16",
                "phases": phases,
                "characters": characters,
                "objects": objects,
            },
        }
    return {
        "script_text": (
            f"[DECLARE] {hook_question} Let's watch the story of '{title}'!\n"
            f"[ASSESSMENT] In a sunny forest lived little TunTun the songbird, alongside a greedy crow. ({angle})\n"
            f"[ISOLATE] One day, TunTun found a shiny golden treasure, sparking greed in the crow's heart.\n"
            f"[PROCESS] The crow tried to take it away, while TunTun gently reminded him that honesty matters most.\n"
            f"[BUILD] The crow's greed landed him in trouble, and kind-hearted TunTun stepped in to help him.\n"
            f"[REVEAL] The crow learned his lesson — true happiness comes from honesty and kindness, not greed!"
        ),
        "seo_title": f"{title} | Moral Cartoon Story",
        "seo_description": f"{title} — {angle}",
        "hashtags": "#TunTunToli #MoralStory #KidsCartoon #Shorts",
        "tags": "tuntuntoli, moral story, kids cartoon, animated short",
    }


def fallback_script_payload(topic: str, language: str) -> dict[str, str]:
    if language.startswith("hi"):
        return {
            "script_text": (
                f"[DECLARE] क्या आपने कभी सोचा है — {topic}?\n"
                f"[ASSESSMENT] बाहर से यह बिल्कुल साधारण लगता है, लेकिन असली कहानी इसके अंदर छिपी है।\n"
                f"[ISOLATE] सबसे पहले इसके मुख्य हिस्से को ध्यान से देखिए जहाँ पहला बदलाव शुरू होता है।\n"
                f"[PROCESS] फिर एक के बाद एक सटीक स्टेप्स मिलकर पूरी ऊर्जा और सिस्टम को नियंत्रित करते हैं।\n"
                f"[BUILD] जब सारे हिस्से एक साथ तालमेल में काम करते हैं, तब असली जादू दिखता है।\n"
                f"[REVEAL] और इसी वजह से यह पूरा सिस्टम बिना किसी नुकसान के हर दिन परफेक्ट काम करता है!"
            ),
            "seo_title": f"{topic[:85]} | जानिए असली विज्ञान ⚡",
            "seo_description": f"इस शॉर्ट वीडियो में सरल हिंदी और 3D विजुअल्स के साथ समझिए: {topic}",
            "hashtags": "#Shorts #HindiFacts #ScienceInHindi #Explained #HowItWorks",
            "tags": "hindi facts, science explained, how it works, youtube shorts, educational reel",
        }
    return {
        "script_text": (
            f"[DECLARE] Have you ever wondered: {topic}?\n"
            f"[ASSESSMENT] From the outside it looks simple, but the real magic happens inside.\n"
            f"[ISOLATE] First, zoom into the core component where the initial transformation begins.\n"
            f"[PROCESS] Step by step, precision engineering converts raw input into controlled output.\n"
            f"[BUILD] When every stage works in sync, the entire system stabilizes.\n"
            f"[REVEAL] And that is how it delivers safe, reliable results every single time!"
        ),
        "seo_title": f"{topic[:85]} | Explained in 35s",
        "seo_description": f"A clear visual breakdown of: {topic}",
        "hashtags": "#Shorts #HowItWorks #ScienceExplained #TechFacts",
        "tags": "how it works, science explained, shorts, reels, educational",
    }


def build_structured_storyboard_prompt(handoff: dict, visual_style: str) -> str:
    """Build a storyboard prompt using the full structured Agent 2 -> Agent 3 handoff."""
    import json as _json

    target_dur = int(handoff.get("target_duration_seconds", 56))
    scene_rule = (
        "8 scenes x 7s = 56s (moral story)"
        if target_dur <= 56
        else "10 scenes x 6s = 60s (comedy episode)"
    )

    return (
        f"Convert this structured story handoff into an ordered vertical ({handoff.get('aspect_ratio', '9:16')}) storyboard.\n"
        f"Visual style: {visual_style}\n"
        f"Target total duration: {target_dur} seconds (LOCKED 55-60s, max 60s). Recommended layout: {scene_rule}.\n\n"
        "RULES:\n"
        "1. Preserve all 6 story_phase values in order (DECLARE -> ASSESSMENT -> ISOLATE -> PROCESS -> BUILD -> REVEAL). A phase may have 1 or more scenes to reach 8 or 10 scenes.\n"
        "2. Also set `phase` on every scene to one of: hook (Scene 1), setup, escalation, payoff, seekh (final scene).\n"
        "3. Every scene MUST have `dialogue_hindi` (exact spoken Hindi line in Devanagari, max 15-18 words for 7s), `speaker` ('narrator' or character name), `emotion`, and `sound_effect`.\n"
        "4. ANTI-REPETITION: No two consecutive scenes may look identical — at least one of location, camera_angle, or character_actions MUST change between consecutive scenes.\n"
        "5. POSE CONTINUITY: Each scene's start_pose MUST connect logically to the previous scene's end_pose.\n"
        "6. VISIBILITY ACCURACY (CRITICAL): character_ids and object_ids MUST contain ONLY characters and objects VISIBLY PRESENT in that scene's frame.\n"
        "7. CANONICAL IDENTITY: In character_description, ALWAYS include the exact canonical visual_appearance and distinguishing_features from the handoff for every visible character_id.\n"
        "8. Sum of scene duration_seconds MUST equal target_duration_seconds (55-60s hard lock).\n\n"
        f"Handoff JSON:\n{_json.dumps(handoff, ensure_ascii=False, indent=2)}\n\n"
        "Return strict JSON array of scene objects with keys: order_index, story_phase, phase, title, narration_text, "
        "dialogue_hindi, speaker, emotion, sound_effect, dialogues (array of {speaker, line}), visual_description, "
        "character_ids (array), object_ids (array), character_description, character_actions, object_position, "
        "foreground_background, camera_angle, lighting_environment, visual_style, start_pose, end_pose, "
        "image_prompt, negative_prompt, video_prompt, duration_seconds."
    )


def _split_hindi_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"[।!?]+", text or "") if p.strip()]
    return parts or [text.strip()]


def _select_topic_camera_shots(context_text: str) -> list[tuple[str, str]]:
    """Return dynamic (camera_angle, lighting_environment) pairs matched to the script topic."""
    low = (context_text or "").lower()
    if any(k in low for k in ("turbine", "airplane", "aeroplane", "jet engine", "turbofan", "compressor", "exhaust", "thrust", "bypass", "हवाई जहाज", "इंजन", "टर्बाइन")):
        return [
            ("Dynamic aerial wide tracking shot, zooming toward aircraft engine, 9:16 vertical", "Bright high-altitude daylight sky with crisp sunlight reflecting off metallic wings"),
            ("Close-up establishing shot with transparent cutaway transition, 9:16 vertical", "Clean bright studio-lit aviation daylight highlighting brushed aluminum casing"),
            ("Front-angle high-speed intake shot looking into giant spinning fan blades, 9:16 vertical", "Cool cyan airflow illumination contrasting against crisp white sky daylight"),
            ("Internal macro cutaway tracking along multi-stage compressor blades, 9:16 vertical", "Precision cool blue-steel metallic rim lighting inside engine core"),
            ("Dramatic interior chamber close-up showing controlled fuel ignition glow, 9:16 vertical", "Intense warm amber-orange combustion glow against dark titanium walls"),
            ("Side cutaway motion shot along turbine blades and central spinning shaft, 9:16 vertical", "Glowing fiery orange exhaust light fading into cool silver shaft reflections"),
            ("Rear low-angle power shot of high-velocity jet exhaust plume, 9:16 vertical", "High-contrast warm thruster glow against crisp blue-white sky"),
            ("Full side-profile technical cutaway showing dual bypass and core airflow paths, 9:16 vertical", "Dual-tone cool cyan bypass light and warm orange core light on clean dark backdrop"),
            ("Split conceptual comparison framing (balloon reaction to jet thrust), 9:16 vertical", "Clean bright educational studio lighting with vivid airflow color contrast"),
            ("Hero wide aerial beauty shot above golden clouds, 9:16 vertical", "Golden-hour sunlit cloudscape with crisp uplifting horizon glow"),
        ]
    if any(k in low for k in ("battery", "charger", "circuit", "microchip", "lithium", "phone", "electricity", "voltage", "बैटरी", "चार्जर")):
        return [
            ("Medium close-up eye-level tech shot, 9:16 vertical", "Clean modern room daylight with soft glowing screen reflection"),
            ("Extreme macro close-up of charging port and cable core, 9:16 vertical", "Crisp cool LED rim light highlighting copper and glass textures"),
            ("High-angle cutaway view across braided cable and desk surface, 9:16 vertical", "Soft shaded indoor light with bright golden energy pulses"),
            ("Dynamic internal circuit macro tracking shot, 9:16 vertical", "Electric cyan and amber trace lighting on matte dark silicon"),
            ("Cross-section cutaway inside lithium-ion battery chamber, 9:16 vertical", "Vibrant glowing blue ion illumination inside metallic honeycomb cells"),
            ("Tight macro push-in on anode carbon lattice layers, 9:16 vertical", "High-contrast luminous cyan glow against deep graphite"),
            ("Wide interior engineering shot of battery management controller, 9:16 vertical", "Balanced cool green safety-light glow across clean circuit pathways"),
            ("Two-layer cutaway medium framing showing regulated flow, 9:16 vertical", "Warm amber regulation light transitioning to calm emerald glow"),
            ("Full battery cross-section hero shot at 100% charge, 9:16 vertical", "Rich luminous emerald-and-blue full-charge radiance"),
            ("Hero front-facing medium close-up with smartphone, 9:16 vertical", "Clean bright optimistic daylight with subtle rim glow"),
        ]
    if any(k in low for k in ("space", "planet", "rocket", "black hole", "galaxy", "orbit", "solar", "अंतरिक्ष", "ग्रह", "रॉकेट")):
        return [
            ("Grand cinematic wide cosmic establishing shot, 9:16 vertical", "Deep starfield contrast with radiant solar rim lighting"),
            ("Slow orbital push-in toward primary celestial body, 9:16 vertical", "Crisp high-contrast space sunlight and cool shadow terminator"),
            ("Extreme close-up surface or event-horizon macro shot, 9:16 vertical", "Dramatic glowing accretion or atmospheric edge light"),
            ("Dynamic low-angle tracking shot past floating orbital debris, 9:16 vertical", "Sharp backlit nebula shafts against velvet-black space"),
            ("Side-profile cutaway diagram framing in zero gravity, 9:16 vertical", "Clean cyan-white scientific illumination"),
            ("Tight push-in on gravitational or propulsion core, 9:16 vertical", "Intense violet-blue energy glow"),
            ("Wide scale-comparison shot across orbital distance, 9:16 vertical", "Clean luminous starlight gradient"),
            ("Sweeping arc shot tracing physical trajectory path, 9:16 vertical", "Glowing golden path lines against deep indigo cosmos"),
            ("Hero pullback revealing full cosmic system, 9:16 vertical", "Balanced radiant starlight and subtle nebula hues"),
            ("Final awe-inspiring front-facing hero horizon shot, 9:16 vertical", "Warm sunrise over planetary limb"),
        ]
    if _is_tuntun_story_topic(context_text):
        return [
            ("Medium close-up, eye-level, 9:16 vertical", "Dappled golden forest sunlight through leaves"),
            ("Extreme macro close-up, 9:16 vertical", "Warm morning glow highlighting object texture"),
            ("High-angle sneaky POV shot, 9:16 vertical", "Shaded tree branch contrast with bright clearing"),
            ("Low-angle wide shot, 9:16 vertical", "Sunbeams filtering onto forest floor clues"),
            ("Dynamic tracking side-angle shot, 9:16 vertical", "Bright shafts of light across winding trail"),
            ("Tight close-up push-in, 9:16 vertical", "Direct bright morning sunlight melting golden sheen"),
            ("Wide reaction shot, 9:16 vertical", "Warm sunlit forest clearing"),
            ("Two-shot medium framing, 9:16 vertical", "Cheerful golden-hour canopy light"),
            ("Over-the-shoulder medium shot, 9:16 vertical", "Soft dappled afternoon sunlight"),
            ("Hero front-facing medium close-up, 9:16 vertical", "Warm celebratory sunlight"),
        ]
    # Neutral topic-adaptive cinematic palette (no hardcoded forest/tree defaults)
    return [
        ("Establishing medium-wide shot, eye-level, 9:16 vertical", "Crisp topic-matched natural cinematic daylight"),
        ("Extreme macro detail close-up, 9:16 vertical", "Focused directional rim light highlighting key subject texture"),
        ("High-angle perspective overview shot, 9:16 vertical", "Clean balanced contrast framing the primary subject"),
        ("Low-angle heroic wide shot, 9:16 vertical", "Dynamic volumetric light rays matching the scene location"),
        ("Smooth side-tracking motion shot, 9:16 vertical", "Clear bright key light following primary action"),
        ("Tight close-up push-in on key detail, 9:16 vertical", "High-clarity accent lighting isolating the active mechanism"),
        ("Wide reaction/consequence shot, 9:16 vertical", "Rich atmospheric lighting matching the scene mood"),
        ("Balanced two-element cutaway medium framing, 9:16 vertical", "Dual-tone complementary lighting separating key elements"),
        ("Over-the-shoulder reveal shot, 9:16 vertical", "Soft dramatic backlight revealing full picture"),
        ("Hero front-facing closing shot, 9:16 vertical", "Warm uplifting daylight across clean topic-matched backdrop"),
    ]


def fallback_structured_storyboard(handoff: dict, visual_style: str) -> list[dict]:
    """Deterministic storyboard fallback producing 8x7s=56s or 10x6s=60s with topic-matched camera/lighting & anti-repetition."""
    chars = {c["character_id"]: c for c in handoff.get("characters", [])}
    objs = {o["object_id"]: o for o in handoff.get("objects", [])}

    context_blob = " ".join(
        [
            str(handoff.get("story_title") or ""),
            str(handoff.get("hook_line") or ""),
            " ".join(str(p.get("visual_description") or "") + " " + str(p.get("narration") or "") for p in handoff.get("phases", [])),
        ]
    )
    camera_shots = _select_topic_camera_shots(context_blob)
    is_tuntun = _is_tuntun_story_topic(context_blob)
    effective_style = str(handoff.get("visual_style") or visual_style).strip()

    all_char_ids = list(chars.keys())
    protagonist_ids = [
        cid for cid in all_char_ids if "tuntun" in cid or "protagonist" in cid or cid.startswith("profile_")
    ] or all_char_ids[:1]
    antagonist_ids = [cid for cid in all_char_ids if cid not in protagonist_ids] or all_char_ids[-1:]

    target_dur = int(handoff.get("target_duration_seconds") or 56)
    phases = handoff.get("phases", [])

    # Build expanded scene specs: 8x7s=56s or 10x6s=60s when target_dur >= 55; else 1 scene per phase
    expanded: list[tuple[dict, int, int, int, str]] = []
    if target_dur >= 55 and len(phases) == 6:
        if target_dur >= 59:
            # 10 scenes x 6s = 60s
            counts = [1, 2, 1, 2, 2, 2]
            per_dur = 6
        else:
            # 8 scenes x 7s = 56s (moral story default)
            counts = [1, 1, 1, 2, 1, 2]
            per_dur = 7
        for p_idx, phase in enumerate(phases):
            c = counts[p_idx]
            for sub in range(c):
                expanded.append((phase, per_dur, sub, c, f"part {sub + 1}/{c}" if c > 1 else ""))
    else:
        for phase in phases:
            expanded.append((phase, int(phase["duration_seconds"]), 0, 1, ""))

    total_scenes = len(expanded)
    scenes: list[dict] = []
    prev_end_pose = "Character resting calmly in starting environment"
    seen_lines: set[str] = set()

    for idx, (phase, sc_dur, part_sub, part_total, part_tag) in enumerate(expanded, start=1):
        pname = phase["phase_name"]
        cam, light = camera_shots[(idx - 1) % len(camera_shots)]

        if pname in ("DECLARE", "ASSESSMENT"):
            c_ids = protagonist_ids
            o_ids = list(objs.keys())
        elif pname in ("ISOLATE", "BUILD"):
            c_ids = antagonist_ids
            o_ids = list(objs.keys())
        elif pname == "PROCESS":
            c_ids = protagonist_ids
            o_ids = []  # Empty nest / clue tracking: stolen object is not visibly present
        else:  # REVEAL
            c_ids = all_char_ids
            o_ids = list(objs.keys())

        visible_char_desc = "; ".join(
            f"{chars[cid]['name']}: {chars[cid]['visual_appearance']} ({chars[cid]['distinguishing_features']})"
            for cid in c_ids
            if cid in chars
        )

        # Map conceptual story phase
        if idx == 1:
            c_phase = "hook"
        elif idx <= 3:
            c_phase = "setup"
        elif idx <= total_scenes - 2:
            c_phase = "escalation"
        elif idx == total_scenes - 1:
            c_phase = "payoff"
        else:
            c_phase = "seekh"

        dlgs = phase.get("dialogues") or []
        narr_parts = _split_hindi_sentences(phase.get("narration", ""))
        if dlgs and (part_total == 1 or part_sub == part_total - 1):
            dialogue_hindi = str(dlgs[0].get("line", "")).strip()
            speaker = str(dlgs[0].get("speaker", "narrator")).strip() or "narrator"
        elif narr_parts:
            # Distribute ALL sentences evenly across part_total sub-scenes so zero lines are dropped
            n_sents = len(narr_parts)
            start_i = (part_sub * n_sents) // part_total
            end_i = ((part_sub + 1) * n_sents) // part_total
            chunk = narr_parts[start_i:end_i]
            if chunk:
                dialogue_hindi = "। ".join(s.rstrip("।.!? ") for s in chunk if s.strip())
            elif part_sub == part_total - 1 and idx == total_scenes and handoff.get("seekh"):
                seekh_cand = str(handoff["seekh"]).strip()
                norm_seekh = re.sub(r"\s+", " ", seekh_cand.rstrip("।.!? ")).lower()
                if norm_seekh not in seen_lines:
                    dialogue_hindi = seekh_cand
                else:
                    dialogue_hindi = "यही इस पूरी कहानी की सबसे बड़ी सीख है।"
            else:
                dialogue_hindi = f"और यही बात इस कहानी को और भी खास बनाती है।"
            speaker = "narrator"
        else:
            dialogue_hindi = str(phase.get("narration", "")).strip()
            speaker = "narrator"

        # Final guard: never repeat the exact same narration/dialogue line twice across scenes
        _UNIQUE_TRANSITIONS = (
            "आइए इसे थोड़ा और करीब से समझते हैं।",
            "यहीं पर कहानी का सबसे दिलचस्प हिस्सा शुरू होता है।",
            "ज़रा ध्यान से देखिए, असली कारण यहीं छिपा है।",
            "आगे जो होता है, वह सचमुच हैरान कर देने वाला है।",
            "अब तस्वीर धीरे-धीरे और साफ़ होने लगती है।",
            "और यहीं से पूरी समझ एक नया मोड़ लेती है।",
            "यही वह पल है जो सब कुछ बदल देता है।",
            "यही थी इस कहानी की असली सीख — अब इसे अपने दोस्तों के साथ ज़रूर सोचें।",
        )
        norm_line = re.sub(r"\s+", " ", dialogue_hindi.rstrip("।.!? ")).lower()
        if norm_line and norm_line in seen_lines:
            if idx == total_scenes:
                dialogue_hindi = _UNIQUE_TRANSITIONS[-1]
            else:
                for cand in _UNIQUE_TRANSITIONS:
                    cand_norm = re.sub(r"\s+", " ", cand.rstrip("।.!? ")).lower()
                    if cand_norm not in seen_lines:
                        dialogue_hindi = cand
                        break
                else:
                    dialogue_hindi = f"दृश्य {idx}: अब कहानी में अगला कदम सामने आता है।"
            norm_line = re.sub(r"\s+", " ", dialogue_hindi.rstrip("।.!? ")).lower()
        if norm_line:
            seen_lines.add(norm_line)

        emotion_map = {
            "hook": "curious",
            "setup": "observant",
            "escalation": "tense",
            "payoff": "relieved",
            "seekh": "wise",
        }
        sfx_map = {
            "hook": "sparkle_chime",
            "setup": "soft_forest_ambience" if is_tuntun else "soft_ambient_bed",
            "escalation": "whoosh_tension",
            "payoff": "comical_boing" if is_tuntun else "energetic_whoosh",
            "seekh": "warm_ending_chime",
        }

        start_pose = prev_end_pose
        end_pose = f"Scene {idx} final pose transitioning from {pname.lower()} action ({part_tag or 'main beat'})"
        prev_end_pose = end_pose

        action_detail = (
            f"{phase['visual_description']} ({part_tag})" if part_tag else phase["visual_description"]
        )

        scenes.append(
            {
                "order_index": idx,
                "story_phase": pname,
                "phase": c_phase,
                "title": f"{pname.title()} ({part_tag})" if part_tag else pname.title(),
                "narration_text": dialogue_hindi,
                "dialogue_hindi": dialogue_hindi,
                "speaker": speaker,
                "emotion": emotion_map.get(c_phase, "curious"),
                "sound_effect": sfx_map.get(c_phase, "soft_ambience"),
                "dialogues": dlgs if speaker != "narrator" else [],
                "visual_description": action_detail,
                "character_ids": c_ids,
                "object_ids": o_ids,
                "character_description": visible_char_desc,
                "character_actions": action_detail,
                "object_position": "Center foreground" if o_ids else "Not present in frame",
                "foreground_background": (
                    f"Foreground: {action_detail}; Background: sunlit forest canopy"
                    if _is_tuntun_story_topic(f"{handoff.get('title', '')} {action_detail}")
                    else f"Foreground: {action_detail}; Background: clean topic-matched environment matching the scene"
                ),
                "camera_angle": cam,
                "lighting_environment": light,
                "visual_style": effective_style,
                "start_pose": start_pose,
                "end_pose": end_pose,
                "image_prompt": f"{effective_style}, {cam}, {light}, {action_detail}. Visible: {visible_char_desc}. No text.",
                "negative_prompt": "no text, no watermark, no logo, no extra main character",
                "video_prompt": f"{cam}, smooth expressive cartoon character animation, {sc_dur} seconds",
                "duration_seconds": sc_dur,
            }
        )
    return scenes


def build_storyboard_prompt(
    topic: str,
    script_text: str,
    character_desc: str,
    visual_style: str,
    scene_count: int,
) -> str:
    return (
        f"Break this script into {scene_count} vertical (9:16) storyboard scenes for topic '{topic}'.\n"
        f"Character reference: {character_desc or 'None'}\n"
        f"Visual style: {visual_style}\n"
        f"Script:\n{script_text}\n\n"
        "Return strict JSON array of scenes with keys: order_index, story_phase, title, narration_text, "
        "visual_description, character_description, camera_angle, lighting_environment, visual_style, "
        "image_prompt, negative_prompt, video_prompt, duration_seconds."
    )


def fallback_storyboard_scenes(
    topic: str,
    script_text: str,
    character_desc: str,
    visual_style: str,
    scene_count: int,
) -> list[dict]:
    phases = [
        StoryPhase.DECLARE,
        StoryPhase.ASSESSMENT,
        StoryPhase.ISOLATE,
        StoryPhase.PROCESS,
        StoryPhase.BUILD,
        StoryPhase.REVEAL,
    ]
    lines = [ln.strip() for ln in script_text.splitlines() if ln.strip()]
    camera_angles = [
        "Dramatic extreme close-up, 9:16 vertical",
        "Cutaway X-ray medium shot",
        "Dynamic tracking macro shot",
        "Overhead 45-degree technical angle",
        "Forward-gliding POV shot",
        "Smooth pull-back reveal shot",
    ]
    lightings = [
        "Moody dark studio with electric cyan rim light",
        "Volumetric amber and cool blue interior glow",
        "Neon blue high-contrast macro lighting",
        "Warm golden magnetic glow on dark background",
        "Crisp futuristic studio key light",
        "Clean emerald & soft white payoff lighting",
    ]
    char_clause = f"{character_desc}, " if character_desc else ""
    scenes = []
    for i in range(scene_count):
        phase = phases[i % len(phases)]
        narration = lines[i] if i < len(lines) else f"Scene {i + 1} narration for {topic}"
        cam = camera_angles[i % len(camera_angles)]
        light = lightings[i % len(lightings)]
        scenes.append(
            {
                "order_index": i + 1,
                "story_phase": phase.value,
                "title": f"{phase.value.title()} — Scene {i + 1}",
                "narration_text": narration,
                "visual_description": f"Visualizing {phase.value} stage for: {topic}",
                "character_description": character_desc,
                "camera_angle": cam,
                "lighting_environment": light,
                "visual_style": visual_style,
                "image_prompt": (
                    f"{visual_style}, {char_clause}{cam}, {light}, "
                    f"illustrating: {narration[:140]}, ultra detailed, no text"
                ),
                "negative_prompt": "text, watermark, blurry, low resolution, distorted anatomy, cluttered",
                "video_prompt": f"{cam} with subtle smooth motion and glowing particles, 5 seconds",
                "duration_seconds": 5,
            }
        )
    return scenes

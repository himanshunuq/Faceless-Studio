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
        f"Generate {count} viral faceless short-video topic ideas for {platform_target} in language='{language}' "
        f"for the niche: '{niche}'.\n"
        "Return strict JSON array of objects with keys: title, hook_question, angle, suggested_phases "
        "(subset of DECLARE, ASSESSMENT, ISOLATE, PROCESS, BUILD, REVEAL)."
    )


def fallback_topic_ideas(niche: str, language: str, count: int) -> list[TopicIdea]:
    is_hindi = language.startswith("hi")
    templates = [
        (
            f"{niche}: असली विज्ञान जो कोई नहीं बताता" if is_hindi else f"The Hidden Science Behind {niche}",
            f"क्या आपने कभी सोचा है कि {niche} असल में अंदर से कैसे काम करता है?" if is_hindi else f"Have you ever wondered how {niche} actually works inside?",
            "Curiosity gap + visual X-ray cutaway breakdown",
            [StoryPhase.DECLARE, StoryPhase.ASSESSMENT, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.REVEAL],
        ),
        (
            f"{niche} की 3 सबसे बड़ी गलतियाँ" if is_hindi else f"3 Common Myths About {niche}",
            f"90% लोग {niche} के बारे में यह एक बात गलत समझते हैं!" if is_hindi else f"90% of people get this one thing wrong about {niche}!",
            "Myth-busting with fast visual contrast",
            [StoryPhase.DECLARE, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.REVEAL],
        ),
        (
            f"60 सेकंड में {niche} का पूरा सच" if is_hindi else f"{niche} Explained in 35 Seconds",
            f"सिर्फ 35 सेकंड में समझिए {niche} का पूरा सिस्टम!" if is_hindi else f"Understand the entire {niche} mechanism in 35 seconds!",
            "Step-by-step transformation",
            [StoryPhase.DECLARE, StoryPhase.ASSESSMENT, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.BUILD, StoryPhase.REVEAL],
        ),
        (
            f"अगर {niche} न हो तो क्या होगा?" if is_hindi else f"What Happens If {niche} Stops Working?",
            f"सोचिए अगर आज {niche} अचानक बंद हो जाए तो क्या होगा?" if is_hindi else f"What would happen if {niche} suddenly disappeared today?",
            "What-if scenario + chain reaction",
            [StoryPhase.DECLARE, StoryPhase.ASSESSMENT, StoryPhase.BUILD, StoryPhase.REVEAL],
        ),
        (
            f"{niche} के पीछे का स्मार्ट डिज़ाइन" if is_hindi else f"Why {niche} Is Designed This Way",
            f"क्या आपने नोटिस किया कि {niche} में यह खास हिस्सा क्यों होता है?" if is_hindi else f"Did you notice why {niche} has this hidden detail?",
            "Micro-detail engineering reveal",
            [StoryPhase.DECLARE, StoryPhase.ISOLATE, StoryPhase.PROCESS, StoryPhase.REVEAL],
        ),
    ]
    ideas: list[TopicIdea] = []
    for idx in range(min(count, len(templates))):
        t, h, a, phases = templates[idx]
        ideas.append(TopicIdea(title=t, hook_question=h, angle=a, suggested_phases=phases))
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
        "- Write a genuine, engaging cartoon/narrative story in natural spoken Hindi suitable for a 35-42s voiceover.\n"
        "- Use Devanagari script for all character names in Hindi scripts (e.g., टुनटुन, कालू कौवा — never Roman script inside Hindi prose).\n"
        "- Follow clear cause-effect across all 6 labeled phases with NO character teleportation.\n"
        if is_story
        else f"- Stay 100% focused on the exact topic '{topic_title or topic}'. Do NOT invent unrelated birds, crows, or forest stories.\n"
        "- Write natural spoken narration in the requested language explaining and visualizing every step/concept of this exact topic across all 6 phases.\n"
        "- Define visual subjects/objects in `objects` and `characters` that genuinely belong to this exact topic.\n"
    )
    return (
        f"Write a {duration_seconds}-second faceless short-video script in language='{language}' (tone={tone}).\n"
        f"Topic Title: {topic_title or topic}\n"
        f"Hook Question: {topic}\n"
        f"Concept / Angle: {topic_angle or 'Engaging visual short'}\n"
        f"Required 6 Phases: {phases_str}\n"
        "Requirements:\n"
        f"{style_guidance}"
        "- Strictly FORBID textbook endings ('नैतिक सीख:') and channel-subscription sentences ('जुड़े रहिए', 'subscribe') inside script_text.\n"
        "- SEO metadata MUST match the actual topic.\n"
        f"Extra instructions: {custom or 'None'}.\n"
        "Return strict JSON object with keys:\n"
        "  story_title (string), target_duration_seconds (int, sum of phase durations), language (string), aspect_ratio ('9:16'),\n"
        "  phases (array of 6 objects in exact order DECLARE, ASSESSMENT, ISOLATE, PROCESS, BUILD, REVEAL; each with: phase_name, narration, dialogues (array of {speaker, line}), duration_seconds (int), visual_description, story_purpose),\n"
        "  characters (array of {character_id, name, visual_appearance, personality, distinguishing_features}),\n"
        "  objects (array of {object_id, name, size, shape, color, texture, visual_appearance, transformation_rules}),\n"
        "  seo_title, seo_description, hashtags, tags."
    )


def fallback_story_script_payload(
    title: str,
    hook_question: str,
    angle: str,
    language: str,
    target_duration_seconds: int = 38,
) -> dict:
    """Topic-aware fallback when Gemini fails; uses TunTunToli bird story only for TunTunToli topics."""
    is_tuntun = _is_tuntun_story_topic(f"{title} {hook_question} {angle}")
    if language.startswith("hi") and not is_tuntun:
        clean_title = (title or hook_question or "Topic").strip()
        phases = [
            {
                "phase_name": "DECLARE",
                "narration": f"{hook_question} आइए देखते हैं {clean_title} के पीछे की असली प्रक्रिया।",
                "dialogues": [],
                "duration_seconds": 6,
                "visual_description": f"Dramatic vertical 9:16 opening hook showcasing {clean_title} in crisp studio lighting.",
                "story_purpose": "Opening curiosity hook",
            },
            {
                "phase_name": "ASSESSMENT",
                "narration": f"सबसे पहले {clean_title} के मुख्य कच्चे हिस्से और शुरुआती रूप को ध्यान से देखा जाता है।",
                "dialogues": [],
                "duration_seconds": 6,
                "visual_description": f"Close-up inspection of raw materials and initial stage of {clean_title}.",
                "story_purpose": "Establish core ingredients/elements",
            },
            {
                "phase_name": "ISOLATE",
                "narration": f"यहीं पर सबसे ज़रूरी स्टेप आता है—{clean_title} के हर हिस्से को अलग करके तैयार किया जाता है।",
                "dialogues": [],
                "duration_seconds": 6,
                "visual_description": f"Isolated macro view of key transformation step in {clean_title}.",
                "story_purpose": "Highlight critical step",
            },
            {
                "phase_name": "PROCESS",
                "narration": f"अब तापमान, समय और सटीक प्रक्रिया से {clean_title} का असली बदलाव शुरू होता है।",
                "dialogues": [],
                "duration_seconds": 7,
                "visual_description": f"Dynamic transformation sequence showing {clean_title} in active production/process.",
                "story_purpose": "Core transformation process",
            },
            {
                "phase_name": "BUILD",
                "narration": f"धीरे-धीरे सारा मिश्रण और ढांचा एक साथ जुड़कर {clean_title} का फाइनल रूप लेने लगता है।",
                "dialogues": [],
                "duration_seconds": 7,
                "visual_description": f"Building anticipation as {clean_title} takes its polished final form.",
                "story_purpose": "Build toward final result",
            },
            {
                "phase_name": "REVEAL",
                "narration": f"और इस तरह तैयार होता है शानदार {clean_title}—एकदम परफेक्ट और हैरान करने वाला नतीजा!",
                "dialogues": [],
                "duration_seconds": 6,
                "visual_description": f"Final hero reveal of {clean_title} in rich cinematic lighting, 9:16 vertical.",
                "story_purpose": "Final reveal payoff",
            },
        ]
        characters = [
            {
                "character_id": "presenter",
                "name": "विज़ुअल गाइड",
                "visual_appearance": "Clean cinematic hands / studio visual focus matching the topic",
                "personality": "Clear, curious, engaging",
                "distinguishing_features": "Consistent warm studio lighting",
            }
        ]
        objects = [
            {
                "object_id": "main_subject",
                "name": clean_title,
                "size": "Center-frame hero scale",
                "shape": "Authentic to topic",
                "color": "Rich natural tones",
                "texture": "Detailed high-resolution surface",
                "visual_appearance": f"Authentic visual representation of {clean_title}",
                "transformation_rules": f"Progresses step-by-step from raw stage to finished {clean_title}",
            }
        ]
        script_text = "\n".join(f"[{p['phase_name']}] {p['narration']}" for p in phases)
        return {
            "script_text": script_text,
            "seo_title": f"{clean_title} | #Shorts",
            "seo_description": f"{clean_title} — {hook_question}",
            "hashtags": "#Shorts #HindiFacts #Explained",
            "tags": f"{clean_title}, hindi shorts, explained",
            "handoff": {
                "story_title": clean_title,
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
                "narration": f"{hook_question} जंगल में टुनटुन चिड़िया को झाड़ियों के पीछे एक चमकती चीज़ मिली।",
                "dialogues": [],
                "duration_seconds": 6,
                "visual_description": "TunTun peeks behind green forest bushes as a warm golden glow lights up her face.",
                "story_purpose": "Opening curiosity hook and object discovery",
            },
            {
                "phase_name": "ASSESSMENT",
                "narration": "टुनटुन ने पास से देखा—वह भारी था और उससे मीठी खुशबू आ रही थी। उसने सोचा, क्या यह जादुई सोने का अंडा है?",
                "dialogues": [],
                "duration_seconds": 7,
                "visual_description": "Close-up of a lemon-sized, orange-gold textured object glistening with dew while TunTun inspects it.",
                "story_purpose": "Establish object identity and subtle fruit clues without spoiling the twist",
            },
            {
                "phase_name": "ISOLATE",
                "narration": "पास के पेड़ से कालू कौवा चुपचाप देख रहा था। टुनटुन के जाते ही कालू ने उसे उठा लिया।",
                "dialogues": [{"speaker": "कालू कौवा", "line": "वाह! आज तो मेरी लॉटरी लग गई!"}],
                "duration_seconds": 6,
                "visual_description": "Kallu Crow swoops down from a high branch and snatches the golden object with a greedy grin.",
                "story_purpose": "Theft inciting incident and antagonist introduction",
            },
            {
                "phase_name": "PROCESS",
                "narration": "टुनटुन लौटी तो घोंसला खाली था। जमीन पर कालू के काले पंख और मीठी खुशबू देखकर टुनटुन पीछा करने लगी।",
                "dialogues": [],
                "duration_seconds": 6,
                "visual_description": "TunTun discovers her empty nest, spots black feathers and golden scent trails, and flies after them.",
                "story_purpose": "Clue tracking and rising suspense",
            },
            {
                "phase_name": "BUILD",
                "narration": "धूप पड़ते ही उस चीज़ की सुनहरी परत पिघलने लगी और वह एक चिपचिपा मीठा जंगली फल निकला, जिससे कालू के पंख चिपक गए।",
                "dialogues": [],
                "duration_seconds": 7,
                "visual_description": "Sunlight melts the golden dew layer into sticky sweet juice that glues Kallu Crow's wings.",
                "story_purpose": "Gradual sunlight transformation and climax",
            },
            {
                "phase_name": "REVEAL",
                "narration": "टुनटुन वहाँ पहुँची तो कालू गोल-गोल घूम रहा था। टुनटुन हँस पड़ी।",
                "dialogues": [{"speaker": "टुनटुन", "line": "कालू भैया, चोरी का फल हमेशा चिपचिपा ही होता है!"}],
                "duration_seconds": 6,
                "visual_description": "TunTun laughs from a branch while Kallu Crow spins comically stuck in the sticky fruit.",
                "story_purpose": "Humorous payoff and resolution",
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
            "seo_description": f"{title} — {angle} देखिए टुनटुन चिड़िया की यह प्यारी और मजेदार हिंदी कार्टून कहानी।",
            "hashtags": "#TunTunToli #HindiKahani #HindiCartoon #MoralStory",
            "tags": "tuntuntoli, hindi moral story, kids cartoon hindi, tuntun chidiya, kallu kauwa",
            "handoff": {
                "story_title": title,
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

    return (
        f"Convert this structured story handoff into an ordered vertical ({handoff.get('aspect_ratio', '9:16')}) storyboard.\n"
        f"Visual style: {visual_style}\n"
        f"Target total duration: {handoff.get('target_duration_seconds', 38)} seconds.\n\n"
        "RULES:\n"
        "1. Preserve all 6 phases in order (DECLARE -> ASSESSMENT -> ISOLATE -> PROCESS -> BUILD -> REVEAL). A phase may have 1 or more scenes.\n"
        "2. Do NOT invent new characters or objects; only reference character_ids and object_ids defined in the handoff.\n"
        "3. VISIBILITY ACCURACY (CRITICAL): character_ids and object_ids MUST contain ONLY characters and objects VISIBLY PRESENT in that scene's frame. "
        "If a character left (e.g. TunTun went to drink water) or is not visible, do NOT include their ID. "
        "If the golden fruit is stolen/missing (e.g. empty-nest scene), do NOT include its object_id; describe clues like black feathers or scent trails in visual_description.\n"
        "4. CANONICAL IDENTITY: In character_description, ALWAYS include the exact canonical visual_appearance and distinguishing_features from the handoff for every visible character_id (never shorten TunTun to 'cute bird'). Keep visible object descriptions faithful to the handoff.\n"
        "5. SCENE ACTION & COMPOSITION: Clearly specify character position, expression, action (character_actions), object_position, foreground_background, camera_angle (framing + shot type), and lighting_environment.\n"
        "6. Preserve EVERY narration and dialogue line from the handoff.\n"
        "7. Sum of scene duration_seconds MUST equal target_duration_seconds (within +/- 2s).\n\n"
        f"Handoff JSON:\n{_json.dumps(handoff, ensure_ascii=False, indent=2)}\n\n"
        "Return strict JSON array of scene objects with keys: order_index, story_phase, title, narration_text, "
        "dialogues (array of {speaker, line}), visual_description, character_ids (array), object_ids (array), "
        "character_description, character_actions, object_position, foreground_background, camera_angle, lighting_environment, visual_style, "
        "image_prompt, negative_prompt, video_prompt, duration_seconds."
    )


def fallback_structured_storyboard(handoff: dict, visual_style: str) -> list[dict]:
    """Deterministic storyboard fallback preserving visible characters, objects, dialogues, and exact duration."""
    chars = {c["character_id"]: c for c in handoff.get("characters", [])}
    objs = {o["object_id"]: o for o in handoff.get("objects", [])}
    obj_summary = "; ".join(f"{o['name']}: {o['size']}, {o['shape']}, {o['color']}, {o['texture']}" for o in objs.values())

    camera_shots = {
        "DECLARE": ("Medium close-up, eye-level, 9:16 vertical", "Dappled golden forest sunlight through leaves"),
        "ASSESSMENT": ("Extreme macro close-up, 9:16 vertical", "Warm morning glow highlighting object texture"),
        "ISOLATE": ("High-angle sneaky POV shot, 9:16 vertical", "Shaded tree branch contrast with bright clearing"),
        "PROCESS": ("Dynamic low-angle tracking shot, 9:16 vertical", "Sunbeams filtering onto forest floor clues"),
        "BUILD": ("Tight close-up push-in, 9:16 vertical", "Direct bright morning sunlight melting golden sheen"),
        "REVEAL": ("Two-shot medium framing, 9:16 vertical", "Warm bright forest clearing daylight"),
    }

    all_char_ids = list(chars.keys())
    protagonist_ids = [
        cid for cid in all_char_ids if "tuntun" in cid or "protagonist" in cid or cid.startswith("profile_")
    ] or all_char_ids[:1]
    antagonist_ids = [cid for cid in all_char_ids if cid not in protagonist_ids] or all_char_ids[-1:]

    scenes: list[dict] = []
    for idx, phase in enumerate(handoff.get("phases", []), start=1):
        pname = phase["phase_name"]
        cam, light = camera_shots.get(pname, ("Medium shot, 9:16 vertical", "Natural daylight"))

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

        scenes.append(
            {
                "order_index": idx,
                "story_phase": pname,
                "title": f"{pname.title()} — {phase.get('story_purpose', '')[:40]}",
                "narration_text": phase["narration"],
                "dialogues": phase.get("dialogues", []),
                "visual_description": phase["visual_description"],
                "character_ids": c_ids,
                "object_ids": o_ids,
                "character_description": visible_char_desc,
                "character_actions": phase["visual_description"],
                "object_position": "Center foreground" if o_ids else "Not present in frame",
                "foreground_background": f"Foreground: {phase['visual_description']}; Background: sunlit forest canopy",
                "camera_angle": cam,
                "lighting_environment": light,
                "visual_style": visual_style,
                "image_prompt": f"{visual_style}, {cam}, {light}, {phase['visual_description']}. Visible: {visible_char_desc}. No text.",
                "negative_prompt": "text, watermark, blurry, distorted anatomy, extra limbs",
                "video_prompt": f"{cam}, smooth expressive cartoon character animation, {phase['duration_seconds']} seconds",
                "duration_seconds": int(phase["duration_seconds"]),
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

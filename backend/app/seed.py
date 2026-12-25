from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CharacterProfile, Project, Scene


def seed_initial_data(db: Session) -> None:
    """Seed the first sample project and reusable character profile if the database is empty."""
    existing = db.scalar(select(Project.id).limit(1))
    if existing is not None:
        return

    existing_char = db.scalar(
        select(CharacterProfile.id).where(
            CharacterProfile.name == "Tech Explainer Mascot (Glowing Blue Electron)"
        )
    )
    if existing_char is None:
        character = CharacterProfile(
            name="Tech Explainer Mascot (Glowing Blue Electron)",
            description=(
                "Cute stylized 3D glowing cyan-blue energy orb character with expressive white eyes, "
                "minimalist futuristic tech aesthetic, clean silhouette, no text"
            ),
            visual_style="Pixar-inspired 3D scientific animation, volumetric lighting, dark studio background, 9:16 vertical",
        )
        db.add(character)

    sample_script = (
        "क्या आपने कभी सोचा है कि दीवार के 220 वोल्ट के सॉकेट से बिजली आपके फोन की छोटी सी बैटरी को जलाए बिना कैसे चार्ज करती है?\n"
        "असली जादू चार्जर के अंदर होता है!\n"
        "सबसे पहले, चार्जर 220 वोल्ट के तेज AC करंट को अंदर लेता है।\n"
        "फिर एक रेक्टिफायर और हाई-फ्रीक्वेंसी ट्रांसफॉर्मर इस खतरनाक वोल्टेज को सुरक्षित 5 से 20 वोल्ट के DC करंट में बदल देते हैं।\n"
        "इसके बाद स्मार्ट IC चिप और USB केबल आपके फोन के साथ बात करते हैं ताकि सही स्पीड से करंट जाए।\n"
        "और आखिर में बैटरी मैनेजमेंट सिस्टम बिजली को सुरक्षित रूप से स्टोर कर लेता है — बिना फोन को नुकसान पहुँचाए!"
    )

    project = Project(
        title="मोबाइल चार्जर कैसे काम करता है? (How Mobile Charger Works)",
        topic="आपका मोबाइल चार्जर बिजली को मोबाइल की बैटरी तक कैसे पहुँचाता है?",
        language="hi",
        platform_target="youtube_shorts",
        status="waiting_for_external_asset",
        script_text=sample_script,
        script_approved=True,
        seo_title="220V से 5V! आपका मोबाइल चार्जर असल में कैसे काम करता है? ⚡📱",
        seo_description=(
            "जानिए कैसे एक छोटा सा मोबाइल चार्जर दीवार के हाई-वोल्टेज AC करंट को आपके फोन की बैटरी के लिए सुरक्षित DC करंट में बदलता है। "
            "Suggested BGM: Subtle futuristic electronic pulse / ambient tech lo-fi (no vocals, -18 LUFS)."
        ),
        hashtags="#Shorts #TechFactsHindi #MobileCharger #ScienceInHindi #HowItWorks",
        notes=(
            "MANUAL ASSETS NEEDED: Generate 6 vertical (9:16) images in Meta AI / Muse AI using the scene prompts, "
            "convert them into 5s clips in Google Flow / Veo, and record/import Hindi voiceover + ambient tech BGM."
        ),
        target_resolution="1080x1920",
        target_fps=30,
    )
    db.add(project)
    db.flush()

    scenes_data = [
        {
            "order_index": 1,
            "story_phase": "DECLARE",
            "title": "Hook: 220V Socket vs Tiny Phone",
            "narration_text": "क्या आपने कभी सोचा है कि दीवार के 220 वोल्ट के सॉकेट से बिजली आपके फोन की छोटी सी बैटरी को जलाए बिना कैसे चार्ज करती है?",
            "visual_description": "Dramatic close-up of a glowing wall power socket with electric arcs facing a sleek smartphone.",
            "image_prompt": "Vertical 9:16 3D scientific animation, dramatic close-up of a glowing Indian wall power socket with bright blue 220V electric arcs facing a modern smartphone, dark moody studio lighting, ultra detailed, Pixar-inspired tech render",
            "negative_prompt": "text, watermark, blurry, low resolution, extra fingers, distorted phone",
            "video_prompt": "Slow dramatic push-in camera toward the glowing socket, subtle crackling blue electricity arcs pulsing toward the smartphone, 5 seconds",
            "duration_seconds": 5,
            "status": "waiting_for_external_asset",
        },
        {
            "order_index": 2,
            "story_phase": "ASSESSMENT",
            "title": "Inside the Charger Adapter",
            "narration_text": "असली जादू चार्जर के अंदर होता है!",
            "visual_description": "X-ray cutaway view of a white mobile charger revealing neatly arranged circuit boards and copper coils.",
            "image_prompt": "Vertical 9:16 3D cutaway X-ray render of a sleek mobile charger adapter, glowing internal PCB, copper transformer coil, capacitors, volumetric cyan and amber rim lighting, dark background",
            "negative_prompt": "text, labels, clutter, messy wires, low quality",
            "video_prompt": "Smooth orbital camera rotation around the transparent X-ray charger revealing internal components lighting up sequentially, 5 seconds",
            "duration_seconds": 5,
            "status": "waiting_for_external_asset",
        },
        {
            "order_index": 3,
            "story_phase": "ISOLATE",
            "title": "AC Input & Rectifier Stage",
            "narration_text": "सबसे पहले, चार्जर 220 वोल्ट के तेज AC करंट को अंदर लेता है और रेक्टिफायर उसे एक दिशा में मोड़ता है।",
            "visual_description": "Glowing cyan electron mascot riding alternating wave pulses into a bridge rectifier chip.",
            "image_prompt": "Vertical 9:16 3D scientific animation, cute glowing cyan-blue energy orb character with expressive eyes riding wavy alternating electric currents into a sleek dark silicon rectifier chip, neon blue studio lighting",
            "negative_prompt": "text, letters, chaotic background, cartoon 2D flat",
            "video_prompt": "Dynamic tracking shot following the glowing blue energy orb as wavy electric pulses straighten into a smooth beam, 5 seconds",
            "duration_seconds": 5,
            "status": "waiting_for_external_asset",
        },
        {
            "order_index": 4,
            "story_phase": "PROCESS",
            "title": "Transformer Steps Down Voltage",
            "narration_text": "फिर एक हाई-फ्रीक्वेंसी ट्रांसफॉर्मर इस खतरनाक वोल्टेज को सुरक्षित 5 से 20 वोल्ट के DC करंट में बदल देता है।",
            "visual_description": "Magnetic field rings around copper coils shrinking a huge lightning bolt into a calm steady stream.",
            "image_prompt": "Vertical 9:16 3D macro render of a high-frequency copper coil transformer with glowing golden magnetic rings transforming intense lightning energy into a calm, steady cyan energy stream, cinematic depth of field",
            "negative_prompt": "text, watermark, noise, oversaturated",
            "video_prompt": "Slow macro zoom through glowing copper coils as intense sparks calm down into a smooth steady cyan flow, 5 seconds",
            "duration_seconds": 5,
            "status": "waiting_for_external_asset",
        },
        {
            "order_index": 5,
            "story_phase": "BUILD",
            "title": "Smart IC & USB Cable Handshake",
            "narration_text": "इसके बाद स्मार्ट IC चिप और USB केबल आपके फोन के साथ बात करते हैं ताकि सही स्पीड से करंट जाए।",
            "visual_description": "Digital data packets and steady power flowing together through a transparent glowing USB-C cable.",
            "image_prompt": "Vertical 9:16 3D futuristic macro shot of a transparent glowing USB-C cable with cyan power stream and tiny golden data light packets traveling toward a smartphone port, dark tech studio",
            "negative_prompt": "text, numbers, blurry cable",
            "video_prompt": "Fast forward-gliding camera following golden data packets and cyan energy flowing smoothly inside the transparent USB-C cable, 5 seconds",
            "duration_seconds": 5,
            "status": "waiting_for_external_asset",
        },
        {
            "order_index": 6,
            "story_phase": "REVEAL",
            "title": "Safe Battery Charging Payoff",
            "narration_text": "और आखिर में बैटरी मैनेजमेंट सिस्टम बिजली को सुरक्षित रूप से स्टोर कर लेता है — बिना फोन को नुकसान पहुँचाए!",
            "visual_description": "Smartphone battery glowing green at 100% with the cute cyan electron mascot resting happily inside.",
            "image_prompt": "Vertical 9:16 3D cutaway of a sleek smartphone showing a glowing emerald-green battery filling up smoothly, cute glowing cyan-blue energy orb character smiling peacefully beside the battery, crisp studio lighting",
            "negative_prompt": "text, percentage numbers, watermark, low detail",
            "video_prompt": "Gentle pull-back reveal as the smartphone battery fills with glowing emerald energy and softly pulses, 5 seconds",
            "duration_seconds": 5,
            "status": "waiting_for_external_asset",
        },
    ]

    for item in scenes_data:
        db.add(Scene(project_id=project.id, **item))

    db.commit()

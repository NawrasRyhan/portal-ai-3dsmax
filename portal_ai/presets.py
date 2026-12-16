"""Built-in architectural visualization prompt presets for Portal AI."""

from __future__ import annotations

from typing import Dict


PRESETS_VERSION = 5

PRESET_GROUPS = (
    "Lighting & Sky",
    "Weather & Seasons",
    "Add & Populate",
    "Materials & Cleanup",
    "Render & Styles",
    "Custom",
)

_CATEGORY_PREFIXES = (
    "Exterior - ",
    "Interior - ",
    "Detail - ",
    "Atmosphere - ",
    "Edit - ",
    "Style - ",
    "Render - ",
)


def classify_preset(name: str) -> str:
    """Return functional group for a preset based on what it does."""
    clean = (name or "").strip()
    if clean not in DEFAULT_ARCHVIZ_PRESETS:
        return "Custom"
    low = clean.lower()
    if any(
        k in low
        for k in (
            "winter",
            "snow",
            "rain",
            "wet",
            "autumn",
            "mist",
            "fog",
            "frost",
        )
    ):
        return "Weather & Seasons"
    if any(
        k in low
        for k in (
            "people",
            "person",
            "lifestyle",
            "pet",
            "animal",
            "bird",
            "populate",
            "plaza",
            "courtyard",
            "landscap",
            "tree",
            "plant",
            "greenery",
            "car",
            "street",
            "stage",
            "curtain",
            "drapery",
        )
    ):
        return "Add & Populate"
    if any(
        k in low
        for k in (
            "golden hour",
            "overcast",
            "blue hour",
            "dusk",
            "midday",
            "daylight",
            "evening",
            "sunbeam",
            "sky",
            "lighting",
            "night",
            "moon",
            "volumetric",
            "sunset",
            "bright",
        )
    ):
        return "Lighting & Sky"
    if any(
        k in low
        for k in (
            "view to render",
            "add realism",
            "photorealism",
            "close-up",
            "close up",
            "macro",
            "bokeh",
            "moodboard",
            "low angle",
            "frog",
            "mockup",
            "axonometr",
            "blueprint",
            "sketch",
            "drone",
            "aerial",
            "lens",
            "tilt-shift",
        )
    ):
        return "Render & Styles"
    if any(
        k in low
        for k in (
            "remove",
            "clean up",
            "floor",
            "oak",
            "surface",
            "travertine",
            "stone",
            "facade",
            "concrete",
            "glass",
            "reflection",
            "reference",
            "texture",
            "material",
            "paint",
            "plaster",
            "restyle",
        )
    ):
        return "Materials & Cleanup"
    return "Custom"


def short_preset_label(name: str) -> str:
    """Strip leading category prefix for compact preset card labels."""
    clean = (name or "").strip()
    for prefix in _CATEGORY_PREFIXES:
        if clean.startswith(prefix):
            return clean[len(prefix) :].strip()
    return clean

DEFAULT_ARCHVIZ_PRESETS: Dict[str, str] = {
    "Exterior - Golden Hour": (
        "Keep the exact composition, building geometry, and materials. "
        "Late afternoon golden hour sunlight at a low warm angle casting long soft shadows. "
        "Clear warm sky transitioning from soft amber near the horizon to pale blue above. "
        "Subtle warm interior glow visible through the glazing, realistic reflections on glass, "
        "and natural photographic dynamic range."
    ),
    "Exterior - Overcast Nordic": (
        "Keep the exact composition, building geometry, and materials. "
        "Soft, diffused overcast Nordic daylight with even, shadowless illumination and subtle ambient occlusion. "
        "Cool-neutral pale gray sky, muted natural foliage tones, matte concrete and timber textures "
        "with realistic weathering, and calm editorial architectural photography feel."
    ),
    "Exterior - Blue Hour / Dusk": (
        "Keep the exact composition, building geometry, and materials. "
        "Deep twilight blue hour sky with cool indigo ambient light balanced against warm 2700K-3000K "
        "interior architectural lighting glowing invitingly through the windows. "
        "Subtle reflections on paving and glass, crisp architectural silhouettes, and natural camera exposure."
    ),
    "Exterior - Crisp Winter Snow": (
        "Keep the exact composition, building geometry, and materials. "
        "Sunny, frosty winter day with low crisp sunlight breaking through bare tree crowns. "
        "Fresh snowdrifts on ground surfaces, grasses covered with frost and snow, subtle warm light "
        "inside the building behind slightly reflective transparent glass, and clean cold air clarity."
    ),
    "Exterior - Rainy / Wet Reflections": (
        "Keep the exact composition, building geometry, and materials. "
        "Just after a rain shower under moody overcast clouds. Wet asphalt and stone paving with "
        "shallow puddles reflecting the building facade and warm interior lights. "
        "Damp darkened concrete and timber surfaces, lush saturated greenery, and natural cinematic contrast."
    ),
    "Exterior - Midday Mediterranean": (
        "Keep the exact composition, building geometry, and materials. "
        "Bright, crisp midday Mediterranean sun with high-contrast sharp shadows and vibrant natural colors. "
        "Clear deep azure sky, sun-bleached stone and plaster textures, warm timber warmth, "
        "and authentic architectural magazine daylight photography."
    ),
    "Exterior - Autumn Morning Mist": (
        "Keep the exact composition, building geometry, and materials. "
        "Early autumn morning with soft golden-pink low sun filtering through light atmospheric mist. "
        "Warm amber and ochre foliage, dewy grass, soft distant haze creating depth, "
        "and gentle warm highlights across the facade."
    ),
    "Interior - Soft Natural Daylight": (
        "Keep the exact composition, room geometry, and furniture layout. "
        "Abundant soft, diffused natural daylight entering through the windows, gently illuminating "
        "the room with realistic indirect bounce light and soft contact shadows. "
        "Authentic wood grain, natural fabric weaves, subtle surface imperfections, and true-to-life white balance."
    ),
    "Interior - Warm Evening Mood": (
        "Keep the exact composition, room geometry, and furniture layout. "
        "Cozy evening atmosphere with deep twilight visible outside the windows and warm 2700K artificial "
        "pendant, recessed, and accent lighting inside. Soft pools of warm light, rich material depth, "
        "subtle specular highlights, and balanced interior photography exposure."
    ),
    "Interior - Morning Sunbeams": (
        "Keep the exact composition, room geometry, and furniture layout. "
        "Crisp early morning sunbeams streaming diagonally through the windows, casting sharp warm patches "
        "of light across the floor and walls with soft bounced fill in the shadows. "
        "Subtle dust-free air clarity, tactile natural materials, and authentic architectural photography."
    ),
    "Detail - Architectural Close-Up": (
        "Keep the exact framing, geometry, and material boundaries. "
        "Shot on a full-frame camera with an 85mm lens and shallow depth of field. "
        "Emphasize tactile micro-textures, realistic joints, subtle natural weathering, "
        "and physically accurate specular reflections under soft directional daylight."
    ),
    "Edit - Add People (Photorealism OFF)": (
        "Keep everything in the scene, lighting, and materials exactly as is. "
        "Add two casually dressed people walking naturally through the space at accurate architectural scale, "
        "with realistic shadows and reflections matching the existing lighting."
    ),
    "Edit - Remove Object / Clean Up": (
        "Remove the masked object completely and reconstruct the background surfaces, shadows, and "
        "perspective seamlessly so the area looks natural and untouched, matching surrounding materials and lighting."
    ),
    "Edit - Replace Sky (Soft Clouds)": (
        "Replace only the sky with a realistic architectural photography sky featuring soft, wispy high-altitude "
        "clouds and gentle daylight gradient, preserving building edges, glazing reflections, and overall exposure."
    ),
    "Edit - Replace Sky (Dramatic Sunset)": (
        "Replace only the sky with a rich golden-amber and soft magenta sunset sky with scattered clouds, "
        "matching the warm horizon glow naturally along the skyline without altering building geometry."
    ),
    "Edit - Add Lush Landscaping & Trees": (
        "Add realistic architectural landscaping, ornamental grasses, shrubs, and mature trees with natural "
        "leaf variation and soft dappled shadows matching the scene's sun direction and scale."
    ),
    "Edit - Add Indoor Plants & Greenery": (
        "Add a sculptural indoor plant in a minimalist ceramic or stone planter matching the interior style, "
        "with realistic foliage translucency, natural contact shadows, and proper scale."
    ),
    "Edit - Add Cars / Street Life": (
        "Add modern European passenger cars parked or driving naturally along the street at accurate "
        "architectural scale, with realistic paint reflections, glass transparency, and ground contact shadows."
    ),
    "Edit - Stage Empty Interior (Modern)": (
        "Furnish the masked area with tasteful, minimalist contemporary architectural furniture—natural linen "
        "seating, warm oak accents, and subtle decor—matching the room perspective, scale, and daylight."
    ),
    "Edit - Upgrade Floor Material (Warm Oak)": (
        "Replace the masked floor surface with wide-plank matte oiled European oak parquet, featuring subtle "
        "natural wood grain variation, fine plank seams, and physically accurate soft specular sheen."
    ),
    "Edit - Upgrade Surface (Travertine / Stone)": (
        "Replace the masked surface with honed natural travertine stone slabs featuring subtle organic veining, "
        "crisp architectural joints, and realistic matte-satin light response."
    ),
    "Edit - Upgrade Facade (Architectural Concrete)": (
        "Replace the masked facade surface with high-end board-formed or fair-faced architectural concrete, "
        "featuring subtle formwork seams, tie-hole details, and authentic micro-texture weathering."
    ),
    "Edit - Add Warm Accent Lighting": (
        "Add subtle 2700K warm architectural accent lighting—recessed cove glow and soft fixture illumination—"
        "casting natural warm pools of light onto adjacent surfaces while preserving geometry."
    ),
    "Edit - Fix Glass Reflections & Interior Depth": (
        "Refine the masked glazing with realistic architectural glass reflections of the surrounding sky and "
        "environment, paired with subtle depth and warm interior visibility behind the panes."
    ),
    "Edit - Add Soft Curtain / Drapery": (
        "Add floor-to-ceiling sheer natural linen curtains hanging in soft vertical folds beside the window, "
        "gently diffusing incoming daylight with realistic fabric translucency."
    ),
    "Edit - Match Reference Material / Style": (
        "Update the masked region to match the material texture, color palette, surface finish, and lighting "
        "mood of the provided reference image while keeping geometry and perspective locked."
    ),
    "Edit - Enhance Texture & Micro-Details": (
        "Sharpen and enrich the masked area with crisp photographic micro-textures, natural surface "
        "imperfections, clean material joints, and realistic light-to-shadow transitions without altering layout."
    ),
    "Edit - Convert Day to Cozy Night": (
        "Transform the masked scene into an evening architectural photograph with deep twilight ambiance, "
        "balanced 2700K warm interior illumination, and realistic reflections while keeping geometry intact."
    ),
    "Edit - Blurred People (Motion)": (
        "Keep the architecture, lighting, and materials unchanged. Add casually dressed people walking "
        "through the space with realistic long-exposure motion blur trails, accurate architectural scale, "
        "and matching floor shadows."
    ),
    "Edit - Add Pet / Animal": (
        "Add a realistic dog or cat resting naturally in the masked area at accurate scale, with lifelike "
        "fur shading, natural posture, and soft contact shadows matching the room lighting."
    ),
    "Atmosphere - Night to Day": (
        "Keep the exact architecture, framing, and materials. Relight this night scene into crisp, natural "
        "daylight with balanced sun direction, clear sky illumination, and realistic ambient bounce light."
    ),
    "Atmosphere - Volumetric Sunbeams": (
        "Keep the exact composition and materials. Introduce cinematic volumetric sunlight rays streaming "
        "through the openings with subtle atmospheric light scatter and gentle contrast depth."
    ),
    "Atmosphere - Dense Fog": (
        "Keep the exact architecture and foreground clarity. Add realistic atmospheric fog enveloping the "
        "midground and distant background, softly muting distant contrast while preserving crisp foreground details."
    ),
    "Render - View to Render": (
        "Translate this raw 3D viewport or clay model into a photorealistic architectural photograph. "
        "Strictly preserve all building edges, geometry, proportions, and camera perspective while applying "
        "physically accurate materials, realistic glazing reflections, and natural daylight."
    ),
    "Render - Add Realism": (
        "Enhance this architectural render with deeper micro-contrast, crisp ambient occlusion in crevices, "
        "subtle natural material imperfections, and balanced photographic dynamic range without altering design."
    ),
    "Detail - Close Up (Shallow DOF)": (
        "Focus tightly on the architectural or furniture detail with a shallow depth of field, soft natural "
        "background bokeh, tactile surface micro-textures, and realistic directional light."
    ),
    "Style - Physical Mockup Model": (
        "Transform this design into a physical architectural scale model crafted from matte white foam board, "
        "basswood timber, and clear acrylic glazing, resting on a clean studio presentation table with soft studio lighting."
    ),
    "Style - Axonometry Cutaway": (
        "Present this architecture as a clean 3D orthographic axonometric cutaway visualization with crisp "
        "structural edges, balanced soft studio illumination, and neutral architectural presentation backdrop."
    ),
    "Style - Architectural Blueprint": (
        "Convert this architectural view into a crisp technical blueprint drawing featuring precise white "
        "linework, subtle dimension ticks, and hatching on a classic deep architectural blueprint background."
    ),
    "Style - Hand-Drawn Sketch": (
        "Convert this architectural view into an expressive hand-drawn architectural illustration with loose "
        "black ink pen linework, subtle pencil hatching, and light watercolor washes on textured paper."
    ),
    "Atmosphere - Make Brighter": (
        "Increase natural daylight brightness, softly lift shadow areas, and keep highlights clean and "
        "natural without overexposing white surfaces."
    ),
    "Edit - Add Birds in Sky": (
        "Add a small flock of distant birds gliding naturally across the upper sky, matching the scene's "
        "atmospheric haze and lighting."
    ),
    "Edit - Populate Plaza / Courtyard": (
        "Populate the plaza or courtyard with relaxed visitors walking naturally through the space at "
        "accurate architectural scale, with realistic shadows and natural lighting."
    ),
    "Edit - Repaint Facade Plaster": (
        "Repaint the exterior facade walls with a refined matte plaster finish, preserving all "
        "architectural proportions, joints, and natural shadows."
    ),
    "Edit - Paint Feature Wall": (
        "Paint the masked interior feature wall with a smooth dead-flat matte architectural paint finish, "
        "preserving natural light falloff and subtle wall shadows."
    ),
    "Edit - Restyle Interior Accent": (
        "Restyle the masked interior element using tactile matte lacquer and subtle warm material accents, "
        "keeping the room geometry and lighting unchanged."
    ),
    "Render - Drone / Aerial View": (
        "Reframe as an elevated aerial drone perspective showing the surrounding landscape context, "
        "site pathways, and roof geometry cleanly."
    ),
    "Render - Tilt-Shift Camera Lens": (
        "Architectural photograph captured on a 24mm tilt-shift lens with clean two-point vertical "
        "alignment, crisp architectural focus, and balanced natural exposure."
    ),
    "Edit - Lifestyle Person Action": (
        "Add a person naturally performing an action within the environment, realistic body movement "
        "and interaction with surroundings, authentic lifestyle atmosphere."
    ),
    "Detail - Extreme Macro Surface": (
        "Extreme macro close-up of a material surface from the scene, revealing fine texture and "
        "realistic imperfections, with surrounding objects softly visible in the background, "
        "cinematic macro photography with shallow depth of field."
    ),
    "Detail - Everyday Activity Close-Up": (
        "Close-up of everyday activity within the environment, natural interaction and cinematic "
        "depth of field."
    ),
    "Detail - Bokeh Close-Up": (
        "Create a beautiful closeup shot showing one of the detail of this image, use depth of field "
        "to blur, add bokeh, show details on focus, add some detailed, small objects."
    ),
    "Atmosphere - Moody Moonlight Night": (
        "Convert the daytime scene into a moody nighttime shot. Bright moon as the primary light "
        "source from window invisible in the scene, soft rim light outlining objects. Warm interior "
        "lights contrasting with cool moonlight tones. Add slight atmospheric haze or moisture for a "
        "cinematic feel. Realistic shadows, natural night white balance, high quality, dramatic "
        "cinematic look."
    ),
    "Render - Photorealism Boost": (
        "Make this render photorealistic, add shadows, contrast light, enhance textures."
    ),
    "Render - Low Angle (Frog View)": (
        "Lower the camera viewpoint and change to a dynamic frog perspective using a wide-angle lens."
    ),
    "Style - Material Moodboard": (
        "Create a high-end interior design material moodboard using only the materials present in "
        "the 3D scene. Arrange the samples in an artistic, layered composition similar to luxury "
        "architectural boards, with realistic textures, shadows, and soft studio lighting. Include "
        "stone, wood, fabric, metal, and color swatches exactly as they appear in the scene, "
        "presented as physical material tiles and samples. Use a refined neutral background, elegant "
        "styling, and balanced layout to achieve a premium, photorealistic moodboard aesthetic."
    ),
    "Render - Drone View (Wide Context)": (
        "Move the camera to a high drone viewpoint above the scene, revealing a large surrounding "
        "environment around the project. Keep the main object clearly visible while preserving "
        "original frame proportions and composition."
    ),
}

#version 440
// High-contrast glowing flowing lines derived dynamically from the chosen Appearance
// core colour palette (accent, accent2, accent3, highlight, baseTint).
// Every time harmonic uses exact integer multiples of `t` (0..2*PI) for a seamless loop.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 accent;     // primary core colour
    vec4 accent2;    // analogous brighter companion (+27 deg)
    vec4 accent3;    // deeper secondary companion (-30 deg)
    vec4 highlight;  // luminous high-contrast filament core
    vec4 baseTint;   // deep tinted obsidian background base
    float t;         // 0 .. 2*PI
    float aspect;    // width / height
    // The player's moves (Motion.qml, driven by LiquidBackdrop):
    float flow;      // extra phase: the ribbons drift sideways with a move
    float swell;     // the whole field rises (fraction of the screen)
    float surge;     // energy: brighter, taller, for a moment
    float front;     // x of a crest sweeping across with the cards (0..1, <0 none)
    float frontAmp;  // its height
    vec2 focusAt;    // where the selection is (0..1)
    float focusPull; // how much the ribbons lean towards it
    float reveal;    // 0..1: drawn in from the left (boot); 1 = all there
    float light;     // 0..1: the whole field's luminance (Motion.lineLight)
};

float ribbon(vec2 uv, float baseY, float amp1, float freq1, float phase1, float speed1,
             float amp2, float freq2, float phase2, float speed2, float thickness) {
    float lift = 1.0 + surge * 0.55;
    float wave = baseY - swell
               + lift * amp1 * sin(uv.x * freq1 + t * speed1 + phase1 + flow * speed1)
               + lift * amp2 * sin(uv.x * freq2 - t * speed2 + phase2 - flow * 0.6);
    // The crest that travels with the cards: the ribbons heave up as it passes.
    if (front > -0.5) {
        float k = (uv.x - front) / 0.11;
        wave -= frontAmp * 0.07 * exp(-k * k) * (0.6 + 0.4 * sin(baseY * 17.0));
    }
    // Leaning towards the selection, softly, nearest where it is.
    float near = exp(-pow((uv.x - focusAt.x) / 0.22, 2.0));
    wave += focusPull * near * (focusAt.y - wave) * 0.12;
    thickness *= 1.0 + surge * 0.35;
    float d = abs(uv.y - wave);
    float core = exp(-pow(d / (thickness * 0.35), 2.0));
    float halo = exp(-d / (thickness * 4.5)) * 0.55;
    float mist = exp(-d / (thickness * 14.0)) * 0.16;
    return core + halo + mist;
}

void main() {
    vec2 uv = qt_TexCoord0;
    // Deep high-contrast obsidian base tinted toward the chosen Appearance colour
    vec3 bgTop = mix(vec3(0.022, 0.024, 0.032), baseTint.rgb, 0.72);
    vec3 bgBot = mix(vec3(0.038, 0.032, 0.048), baseTint.rgb * 1.65, 0.80);
    vec3 bg = mix(bgTop, bgBot, uv.y * 0.8 + uv.x * 0.2);

    // Subtle radial underglow driven by primary + secondary palette colours
    vec2 glowCenter = vec2(0.55 + 0.12 * sin(t), 0.52 + 0.08 * cos(t));
    float radial = exp(-dot((uv - glowCenter) * vec2(aspect, 1.0), (uv - glowCenter) * vec2(aspect, 1.0)) * 2.2);
    bg += mix(accent.rgb, accent3.rgb, 0.45) * 0.20 * radial;

    // Palette colours directly from the chosen Appearance core colour
    vec3 c1      = accent.rgb;
    vec3 c2      = accent2.rgb;
    vec3 c3      = accent3.rgb;
    vec3 cMid    = mix(accent.rgb, accent2.rgb, 0.55);
    vec3 cBright = highlight.rgb;

    vec3 glow = vec3(0.0);

    // 6 intersecting luminous high-contrast energy ribbons
    float r1 = ribbon(uv, 0.26, 0.11, 4.2, 0.0,  1.0, 0.045, 8.5, 1.2, 2.0, 0.011);
    float r2 = ribbon(uv, 0.42, 0.13, 3.4, 1.7, -1.0, 0.050, 7.1, 0.4, 2.0, 0.014);
    float r3 = ribbon(uv, 0.54, 0.10, 5.1, 3.1,  2.0, 0.038, 9.6, 2.5, 1.0, 0.009);
    float r4 = ribbon(uv, 0.66, 0.12, 3.8, 4.4, -1.0, 0.042, 6.4, 3.8, 2.0, 0.013);
    float r5 = ribbon(uv, 0.78, 0.09, 4.7, 2.2,  1.0, 0.035, 8.0, 5.1, 3.0, 0.010);
    float r6 = ribbon(uv, 0.36, 0.15, 2.6, 5.0,  1.0, 0.030, 5.8, 1.9, 1.0, 0.007);

    float pulse1 = 0.75 + 0.35 * sin(uv.x * 3.14159 - t * 1.0);
    float pulse2 = 0.75 + 0.35 * sin(uv.x * 3.14159 + t * 2.0 + 1.5);
    float pulse3 = 0.78 + 0.32 * cos(uv.x * 4.2 - t * 1.0 + 0.7);

    glow += c1      * r1 * 0.96 * pulse1;
    glow += c2      * r2 * 1.05 * pulse2;
    glow += c3      * r3 * 0.90 * pulse3;
    glow += cMid    * r4 * 0.92 * pulse1;
    glow += c3      * r5 * 0.74 * pulse2;
    glow += cBright * r6 * 0.68 * pulse3;

    // Luminous filament cores where ribbons peak or intersect
    float hot = max(max(r1, r2), max(r3, r4));
    glow += cBright * smoothstep(0.95, 1.65, hot) * 0.48;

    // Brighter for a moment on a beat, and at the crest.
    float crest = front > -0.5 ? exp(-pow((uv.x - front) / 0.14, 2.0)) * frontAmp : 0.0;
    glow *= 1.0 + surge * 0.6 + crest * 0.45;
    // Drawn in from the left (boot): a soft leading edge.
    glow *= smoothstep(reveal * 1.25 - 0.25, reveal * 1.25 - 0.02, uv.x) * -1.0 + 1.0;

    vec3 col = bg + glow;
    col = col / (1.0 + col * 0.28);

    // Subtle vignette framing for crisp readability
    vec2 v = uv - 0.5;
    col *= 1.0 - dot(v, v) * 0.36;
    col *= light;

    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0) * qt_Opacity;
}

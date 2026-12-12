#version 440
// High-contrast warm glowing flowing lines on deep obsidian-charcoal.
// Every time harmonic uses exact integer multiples of `t` (which loops 0..2*PI),
// guaranteeing a 100% seamless loop with zero visible reset.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 accent;
    float t;       // 0 .. 2*PI
    float aspect;  // width / height
};

float ribbon(vec2 uv, float baseY, float amp1, float freq1, float phase1, float speed1,
             float amp2, float freq2, float phase2, float speed2, float thickness) {
    float wave = baseY
               + amp1 * sin(uv.x * freq1 + t * speed1 + phase1)
               + amp2 * sin(uv.x * freq2 - t * speed2 + phase2);
    float d = abs(uv.y - wave);
    // Crisp glowing core + wide soft bloom halo
    float core = exp(-pow(d / (thickness * 0.35), 2.0));
    float halo = exp(-d / (thickness * 4.5)) * 0.55;
    float mist = exp(-d / (thickness * 14.0)) * 0.16;
    return core + halo + mist;
}

void main() {
    vec2 uv = qt_TexCoord0;
    // Deep high-contrast dark obsidian base with subtle warm corner depth
    vec3 bg = mix(vec3(0.032, 0.022, 0.038), vec3(0.075, 0.032, 0.042), uv.y * 0.8 + uv.x * 0.2);

    // Subtle warm radial ember underglow (strictly periodic in t)
    vec2 glowCenter = vec2(0.55 + 0.12 * sin(t), 0.52 + 0.08 * cos(t));
    float radial = exp(-dot((uv - glowCenter) * vec2(aspect, 1.0), (uv - glowCenter) * vec2(aspect, 1.0)) * 2.2);
    bg += vec3(0.18, 0.055, 0.025) * radial;

    // Warm high-contrast palette (molten gold, ember orange, coral crimson, warm rose-gold)
    vec3 gold    = vec3(1.00, 0.78, 0.32);
    vec3 amber   = vec3(1.00, 0.48, 0.14);
    vec3 coral   = vec3(1.00, 0.22, 0.36);
    vec3 apricot = vec3(1.00, 0.64, 0.24);
    vec3 cream   = vec3(1.00, 0.92, 0.74);

    // Slight blend with theme accent if desired, keeping warm high-contrast dominance
    vec3 c1 = mix(amber, accent.rgb, 0.18);
    vec3 c2 = mix(gold,  accent.rgb, 0.12);

    vec3 glow = vec3(0.0);

    // 6 intersecting luminous warm energy ribbons (all integer t multipliers -> seamless)
    float r1 = ribbon(uv, 0.26, 0.11, 4.2, 0.0,  1.0, 0.045, 8.5, 1.2, 2.0, 0.011);
    float r2 = ribbon(uv, 0.42, 0.13, 3.4, 1.7, -1.0, 0.050, 7.1, 0.4, 2.0, 0.014);
    float r3 = ribbon(uv, 0.54, 0.10, 5.1, 3.1,  2.0, 0.038, 9.6, 2.5, 1.0, 0.009);
    float r4 = ribbon(uv, 0.66, 0.12, 3.8, 4.4, -1.0, 0.042, 6.4, 3.8, 2.0, 0.013);
    float r5 = ribbon(uv, 0.78, 0.09, 4.7, 2.2,  1.0, 0.035, 8.0, 5.1, 3.0, 0.010);
    float r6 = ribbon(uv, 0.36, 0.15, 2.6, 5.0,  1.0, 0.030, 5.8, 1.9, 1.0, 0.007);

    // Modulate brightness gently along the horizontal span for lively light travel
    float pulse1 = 0.75 + 0.35 * sin(uv.x * 3.14159 - t * 1.0);
    float pulse2 = 0.75 + 0.35 * sin(uv.x * 3.14159 + t * 2.0 + 1.5);
    float pulse3 = 0.78 + 0.32 * cos(uv.x * 4.2 - t * 1.0 + 0.7);

    glow += c1      * r1 * 0.95 * pulse1;
    glow += c2      * r2 * 1.05 * pulse2;
    glow += coral   * r3 * 0.90 * pulse3;
    glow += apricot * r4 * 0.92 * pulse1;
    glow += coral   * r5 * 0.72 * pulse2;
    glow += cream   * r6 * 0.65 * pulse3;

    // Hot white-gold filament cores where ribbons intersect or peak
    float hot = max(max(r1, r2), max(r3, r4));
    glow += cream * smoothstep(0.95, 1.65, hot) * 0.45;

    // Soft tone-map so bright intersections glow warmly without harsh clipping
    vec3 col = bg + glow;
    col = col / (1.0 + col * 0.28);

    // Subtle vignette framing for high-contrast readability
    vec2 v = uv - 0.5;
    col *= 1.0 - dot(v, v) * 0.38;

    fragColor = vec4(clamp(col, 0.0, 1.0), 1.0) * qt_Opacity;
}

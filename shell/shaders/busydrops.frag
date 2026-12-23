#version 440
// Liquid's busy dots: three drops drifting together and apart, merging as
// they meet (a metaball field), lit like the glass.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;      // px
    float t;        // seconds
    vec4 tint;
};

float drop(vec2 p, vec2 c, float r) { vec2 d = p - c; return r * r / max(dot(d, d), 1e-3); }

void main() {
    vec2 p = qt_TexCoord0 * size;
    float cy = size.y * 0.5;
    float mid = size.x * 0.5;
    float span = size.x * 0.5 - 14.0;
    // The middle drop breathes; the outer two swing in to meet it and out.
    float a = 0.5 + 0.5 * sin(t * 2.4);
    float b = 0.5 + 0.5 * sin(t * 2.4 + 2.1);
    vec2 c0 = vec2(mid - span * (0.35 + 0.65 * a), cy + 1.5 * sin(t * 3.1));
    vec2 c1 = vec2(mid, cy + 1.5 * sin(t * 3.1 + 2.0));
    vec2 c2 = vec2(mid + span * (0.35 + 0.65 * b), cy + 1.5 * sin(t * 3.1 + 4.0));
    float r = 7.0;
    float f = drop(p, c0, r) + drop(p, c1, r * (0.9 + 0.12 * sin(t * 4.8))) + drop(p, c2, r);
    float edge = smoothstep(0.92, 1.08, f);
    // A highlight up and to the left of each drop's mass.
    float hi = smoothstep(1.6, 3.2, drop(p + vec2(2.0, 2.5), c0, r) + drop(p + vec2(2.0, 2.5), c1, r) + drop(p + vec2(2.0, 2.5), c2, r));
    vec3 col = mix(tint.rgb, vec3(1.0), 0.35 * hi);
    fragColor = vec4(col, 1.0) * edge * qt_Opacity;
}

#version 440
// Glossy coloured plastic, the open blade's face: lit from the upper middle,
// darker into the corners, with broad soft swirls of sheen across it.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 tint;
    float w;
    float h;
    float time;
};

float band(float v, float lo) { return smoothstep(lo, 1.0, v); }

void main() {
    vec2 uv = qt_TexCoord0;
    vec2 p = uv * vec2(w / h, 1.0);
    float glow = clamp(1.0 - 0.75 * length((uv - vec2(0.5, 0.32)) * vec2(0.9, 1.25)), 0.0, 1.0);
    // swirls: long curving streaks of light, and the troughs between them
    float s1 = sin(p.x * 2.6 + sin(p.y * 2.1 + time * 0.06) * 1.8 + p.y * 1.4);
    float s2 = sin(-p.x * 1.9 + sin(p.y * 3.3 - time * 0.045 + 1.0) * 1.3 + p.y * 2.9 + 1.7);
    float s3 = sin((p.x * 0.8 + p.y) * 4.4 + sin(p.x * 1.7 + time * 0.03) * 2.2);
    float sheen = band(s1, 0.45) * 0.9 + band(s2, 0.55) * 0.7 + band(s3, 0.75) * 0.35;
    float trough = band(-s1, 0.6) * 0.5 + band(-s2, 0.7) * 0.35;
    vec3 base = tint.rgb;
    vec3 c = base * (0.50 + 0.62 * glow);
    c *= 1.0 - trough * 0.22;
    c += mix(base, vec3(1.0), 0.45) * sheen * 0.22;
    c += vec3(1.0) * pow(sheen / 1.95, 3.0) * 0.10;
    fragColor = vec4(c, 1.0) * qt_Opacity;
}

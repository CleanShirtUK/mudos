#version 440
// Brushed metal: smooth continuous streaks running across, a broad soft band
// of light down from the top, and a touch of tint in the shadows (no hard cell seams).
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

float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }

float smoothNoise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash(i);
    float b = hash(i + vec2(1.0, 0.0));
    float c = hash(i + vec2(0.0, 1.0));
    float d = hash(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    // Smooth anisotropic streaks without abrupt horizontal tile seams
    float streak = smoothNoise2(vec2(px.x / 220.0, px.y * 0.75)) * 0.58
                 + smoothNoise2(vec2(px.x / 95.0 + 7.0, px.y * 2.1)) * 0.30
                 + smoothNoise2(vec2(px.x * 0.12, px.y * 0.9)) * 0.12;
    float light = 0.80 + 0.22 * exp(-pow((qt_TexCoord0.y - 0.18) / 0.32, 2.0))
                - 0.16 * qt_TexCoord0.y;
    float sheen = exp(-pow((qt_TexCoord0.x * 0.6 + qt_TexCoord0.y * 0.4 - 0.42) / 0.16, 2.0)) * 0.10;
    vec3 base = vec3(0.80, 0.83, 0.85);
    vec3 c = base * light * (0.935 + 0.095 * streak) + sheen;
    c = mix(c, c * mix(vec3(1.0), tint.rgb * 1.4, 0.10), 1.0 - light);
    fragColor = vec4(c, 1.0) * qt_Opacity;
}

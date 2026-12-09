#version 440
// Brushed metal: fine streaks running across, a broad soft band of light
// down from the top, a touch of the tint in the shadows.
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
float noise1(float y, float seed) {
    float i = floor(y), f = fract(y);
    return mix(hash(vec2(i, seed)), hash(vec2(i + 1.0, seed)), f * f * (3.0 - 2.0 * f));
}

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    // streaks: each row its own shade, varying slowly along it
    float streak = noise1(px.y * 0.9, floor(px.x / 220.0)) * 0.55
                 + noise1(px.y * 2.7, 7.0 + floor(px.x / 90.0)) * 0.30
                 + hash(vec2(floor(px.x * 0.25), floor(px.y))) * 0.15;
    float light = 0.80 + 0.22 * exp(-pow((qt_TexCoord0.y - 0.18) / 0.32, 2.0))
                - 0.16 * qt_TexCoord0.y;
    // a soft sheen sweeping diagonally
    float sheen = exp(-pow((qt_TexCoord0.x * 0.6 + qt_TexCoord0.y * 0.4 - 0.42) / 0.16, 2.0)) * 0.10;
    vec3 base = vec3(0.80, 0.83, 0.85);
    vec3 c = base * light * (0.93 + 0.10 * streak) + sheen;
    c = mix(c, c * mix(vec3(1.0), tint.rgb * 1.4, 0.10), 1.0 - light);
    fragColor = vec4(c, 1.0) * qt_Opacity;
}

#version 440
// The focus ring's glow (FocusRing): light that fades smoothly away from the
// ring's edge, outwards over `spread` and a little way in, with no edge of
// its own. The ring's box is the item inset by `inset` all round.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;        // px
    float radius;     // the ring's corner radius, px
    float inset;      // from the item's edge to the ring's, px
    float spread;     // how far out the glow reaches, px
    vec4 color;
};

float box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main() {
    vec2 px = qt_TexCoord0 * size;
    vec2 half_ = max(size * 0.5 - vec2(inset), vec2(1.0));
    float d = box(px - size * 0.5, half_, min(radius, min(half_.x, half_.y)));
    float s = d > 0.0 ? spread * 0.45 : spread * 0.12;   // softer outside than in
    float a = exp(-(d * d) / max(s * s, 1.0)) * color.a * qt_Opacity;
    fragColor = vec4(color.rgb * a, a);
}

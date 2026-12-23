#version 440
// The hero art changing over like liquid: a wavy front crosses the screen
// the way the selection went, the old art pouring away ahead of it and the
// new filling in behind, bent and lit along the front. Each art is cropped
// to fill (as Image.PreserveAspectCrop) and drifts slowly (zoom, pan).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float progress;   // 0: the old art, 1: the new
    float newIsB;     // which of the two is the new one
    float dir;        // 1: the front goes left to right, -1: right to left
    float aspect;     // the item's width / height
    float aspectA;    // each art's width / height
    float aspectB;
    float zoomA;      // each art's slow drift
    float zoomB;
    vec2 panA;
    vec2 panB;
};
layout(binding = 1) uniform sampler2D a;
layout(binding = 2) uniform sampler2D b;

vec2 cover(vec2 uv, float ia, float zoom, vec2 pan) {
    vec2 s = ia > aspect ? vec2(aspect / ia, 1.0) : vec2(1.0, ia / aspect);
    return (uv - 0.5) * s / zoom + 0.5 + pan;
}

void main() {
    vec2 uv = qt_TexCoord0;
    float x = dir > 0.0 ? uv.x : 1.0 - uv.x;
    float wav = 0.05 * sin(uv.y * 7.0 + progress * 5.0) + 0.025 * sin(uv.y * 19.0 - progress * 9.0);
    float edge = progress * 1.5 - 0.25 + wav;
    float showNew = 1.0 - smoothstep(edge - 0.14, edge, x);
    float near = exp(-pow((x - edge + 0.07) / 0.07, 2.0)) * step(0.001, progress) * step(progress, 0.999);
    vec2 off = vec2(near * 0.03 * dir, near * 0.008);
    vec4 ca = texture(a, cover(uv + off, aspectA, zoomA, panA));
    vec4 cb = texture(b, cover(uv - off, aspectB, zoomB, panB));
    vec4 oldC = newIsB > 0.5 ? ca : cb;
    vec4 newC = newIsB > 0.5 ? cb : ca;
    vec4 col = mix(oldC, newC, showNew);
    col.rgb += near * 0.10;
    fragColor = col * qt_Opacity;
}

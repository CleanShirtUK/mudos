#version 440
// Light on a chosen card's art (Liquid): a band of light sweeps across it
// as it is chosen (sweep 0..1), then a faint glint drifts over it while it
// stays chosen (idle). Leaning (the lens's speed) tilts the band. Masked to
// the card's rounded corners.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;        // px
    float radius;     // px
    float sweep;      // 0..1 the chosen sweep; outside, none
    float idle;       // the slow glint's phase, 0..1
    float strength;   // 0 (not chosen) .. 1
    float lean;       // -1..1
};

float box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + r;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main() {
    vec2 px = qt_TexCoord0 * size;
    float inside = 1.0 - smoothstep(-1.0, 0.5, box(px - size * 0.5, size * 0.5, radius));
    // Along a diagonal, leaning with the move.
    vec2 uv = qt_TexCoord0;
    float slope = 0.55 + 0.35 * lean;
    float d = uv.x + uv.y * slope;            // 0 .. 1 + slope
    float span = 1.0 + slope;
    float at = mix(-0.35, span + 0.35, sweep);
    float band = exp(-pow((d - at) / 0.16, 2.0)) * step(0.0, sweep) * step(sweep, 1.0);
    float sharp = exp(-pow((d - at - 0.06) / 0.035, 2.0)) * step(0.0, sweep) * step(sweep, 1.0);
    float gat = mix(-0.4, span + 0.4, idle);
    float glint = exp(-pow((d - gat) / 0.3, 2.0)) * 0.14;
    float a = (band * 0.55 + sharp * 0.5 + glint) * strength * inside;
    fragColor = vec4(vec3(1.0), 1.0) * a * qt_Opacity;
}

#version 440
// A slab of coloured glass on a flat page (GlassBlock.qml): a rounded outline
// whose curved rim gathers light, lit from above. The same light as
// liquidglass.frag, with nothing behind it to bend.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;      // item pixels
    float corner;
    vec4 tint;
    float depth;    // how much of the tint the body keeps
};

float box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + r;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main() {
    vec2 p = (qt_TexCoord0 - 0.5) * size, b = size * 0.5;
    float d = box(p, b, corner);
    float aa = clamp(0.5 - d, 0.0, 1.0);
    if (aa <= 0.0) { fragColor = vec4(0.0); return; }
    vec2 e = vec2(0.75, 0.0);
    vec2 g = vec2(box(p + e.xy, b, corner) - box(p - e.xy, b, corner), box(p + e.yx, b, corner) - box(p - e.yx, b, corner));
    vec2 n = g / max(length(g), 1e-3);
    float into = clamp(-d / 16.0, 0.0, 1.0);
    float bend = pow(1.0 - into, 2.2);

    // The body is even, so words on it read: a little darker than the accent,
    // deeper towards the foot.
    vec3 col = tint.rgb * mix(depth, depth - 0.1, qt_TexCoord0.y);
    vec2 light = normalize(vec2(-0.45, -0.9));
    float face = max(dot(n, light), 0.0), back = max(-dot(n, light), 0.0);
    col += tint.rgb * bend * (0.34 * face + 0.22 * back);
    float rim = exp(-pow((d + 1.6) / 1.4, 2.0));
    col += vec3(1.0) * rim * (0.16 + 0.72 * pow(face, 1.5) + 0.34 * pow(back, 2.0));
    fragColor = vec4(min(col, 1.0), 1.0) * aa * qt_Opacity;
}

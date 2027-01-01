#version 440
// A band of silk across the middle of the screen: thin sheets, each between
// two curves that drift apart and cross, bright along one edge and brighter
// still where a sheet is seen edge on. White, premultiplied by how much there
// is of it; `tint` colours it.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;
    float h;
    vec4 tint;
};

void main() {
    float x = qt_TexCoord0.x, y = qt_TexCoord0.y, t = time;
    float soft = 1.3 / h;
    float base = 0.545 + 0.10 * sin(x * 3.4 + t * 0.50 + 0.6) + 0.035 * sin(x * 6.1 - t * 0.37 + 2.0);
    float a = 0.0;
    for (int i = 0; i < 4; i++) {
        float f = float(i);
        float u = base + 0.085 * sin(x * (2.3 + f * 0.55) + t * (0.31 + f * 0.07) + f * 1.7) - 0.055 + 0.02 * f;
        float v = base + 0.095 * sin(x * (2.0 + f * 0.47) - t * (0.27 - f * 0.03) + f * 2.6 + 1.0) + 0.095 - 0.014 * f;
        float d = v - u, w = abs(d);
        float s = clamp((y - u) / (w < 0.002 ? (d < 0.0 ? -0.002 : 0.002) : d), 0.0, 1.0);   // 0 at its crest
        float inside = smoothstep(-soft, soft, y - min(u, v)) * smoothstep(-soft, soft, max(u, v) - y);
        float thin = exp(-w * 11.0);
        float sheen = 0.5 + 0.5 * sin(x * (3.1 + f * 0.8) + t * (0.23 + f * 0.05) + f * 1.3);
        float far = 1.0 - smoothstep(0.45, 1.0, s) * (i % 2 == 1 ? 0.75 : 0.25);
        a += inside * far * (0.042 + 0.07 * thin + (0.05 + 0.24 * sheen * sheen) * exp(-s * 3.6) * (0.25 + 0.75 * thin) + 0.025 * sheen * s);
        a += exp(-abs(y - u) * 200.0) * (0.010 + 0.10 * sheen * sheen * thin) * smoothstep(0.0, 0.012, w);
    }
    a = clamp(a, 0.0, 0.9);
    fragColor = vec4(tint.rgb * a, a) * qt_Opacity;
}

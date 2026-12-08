#version 440
// Slow ribbons of light drifting across the screen: a bright thread each, with
// a faint sheet trailing below it. White, premultiplied; the colour is the
// gradient underneath.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;
    float h;
};

void main() {
    vec2 uv = qt_TexCoord0;
    float a = 0.0;
    for (int i = 0; i < 5; i++) {
        float fi = float(i);
        float y = 0.60 + 0.07 * sin(uv.x * (2.1 + fi * 0.31) + time * (0.21 + fi * 0.045) + fi * 1.9)
                       + 0.03 * sin(uv.x * (4.7 + fi * 0.9) - time * (0.33 + fi * 0.05) + fi * 0.7)
                       + (fi - 2.0) * 0.012;
        float d = (uv.y - y) * h;
        a += exp(-abs(d) / (0.9 + fi * 0.35)) * (0.22 + 0.06 * fi);
        float thick = 46.0 + 34.0 * sin(uv.x * 2.6 + time * 0.17 + fi * 2.3);
        if (d > 0.0) a += exp(-d / thick) * 0.045 * smoothstep(0.0, 6.0, d);
    }
    a = clamp(a, 0.0, 0.85);
    fragColor = vec4(a) * qt_Opacity;
}

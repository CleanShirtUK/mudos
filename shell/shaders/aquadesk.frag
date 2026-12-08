#version 440
// The desktop: deep blue rising to the flavour's colour, with soft ribbons of
// light sweeping across and a glow high on the left.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 tint;
};

void main() {
    vec2 uv = qt_TexCoord0;
    vec3 deep = vec3(0.01, 0.05, 0.18);
    vec3 col = mix(tint.rgb * 0.95, deep, smoothstep(0.0, 1.1, uv.y * 0.8 + uv.x * 0.35));
    for (int i = 0; i < 4; i++) {
        float fi = float(i);
        float y = 0.30 + 0.17 * fi + 0.10 * sin(uv.x * (2.2 + fi * 0.4) + fi * 1.3);
        float d = uv.y - y;
        col += vec3(0.55, 0.80, 1.0) * exp(-d * d / (0.0018 + fi * 0.0012)) * (0.22 - fi * 0.03);
        col += vec3(0.30, 0.55, 0.95) * exp(-d * d / 0.03) * 0.06;
    }
    vec2 g = uv - vec2(0.18, 0.12);
    col += vec3(0.6, 0.85, 1.0) * 0.38 * exp(-dot(g, g) * 7.0);
    fragColor = vec4(col, 1.0) * qt_Opacity;
}

#version 440
// A solid glyph as if pressed from grey metal: white in the picture is the
// glyph, black is cut out of it. A thin light rim follows its edges, and it
// stands a little off the page.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float tone;
    vec2 px;
};
layout(binding = 1) uniform sampler2D source;

float at(vec2 p) {
    return p.x < 0.0 || p.y < 0.0 || p.x > 1.0 || p.y > 1.0 ? 0.0 : texture(source, p).r;
}

void main() {
    vec2 uv = qt_TexCoord0, d = px * 1.5;
    float a = at(uv);
    float around = (at(uv + vec2(d.x, 0.0)) + at(uv - vec2(d.x, 0.0)) + at(uv + vec2(0.0, d.y)) + at(uv - vec2(0.0, d.y))
                  + at(uv + d * 0.7) + at(uv - d * 0.7) + at(uv + vec2(d.x, -d.y) * 0.7) + at(uv + vec2(-d.x, d.y) * 0.7)) / 8.0;
    float rim = clamp((a - around) * 2.4, 0.0, 1.0);
    float body = tone * (1.07 - 0.14 * uv.y) + rim * (0.10 + 0.34 * tone);
    float shadow = max(0.0, at(uv - px * vec2(0.8, 2.0)) - a) * 0.45;
    fragColor = vec4(vec3(min(body, 1.0)) * a, a + shadow * (1.0 - a)) * qt_Opacity;
}

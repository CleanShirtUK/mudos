#version 440
// A halo: the dark glow around a label's letters. The letters' shape (the
// source's alpha) grown by `radius` and softened, drawn in `color` behind
// them. Not the letters themselves: they are drawn on top, untouched.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;        // the source texture's area, item pixels
    float radius;     // how far the glow reaches past the letters, item pixels
    vec4 color;
};
layout(binding = 1) uniform sampler2D source;

void main() {
    vec2 px = 1.0 / max(size, vec2(1.0));
    float near = texture(source, qt_TexCoord0).a;   // grown: dense right at the letters
    float far = 0.0;                                // softened: fading out to the radius
    for (int i = 0; i < 16; i++) {
        float t = float(i) * 0.39269908;            // 2π / 16
        vec2 d = vec2(cos(t), sin(t));
        near = max(near, texture(source, qt_TexCoord0 + d * radius * 0.3 * px).a);
        far += texture(source, qt_TexCoord0 + d * radius * px).a
             + texture(source, qt_TexCoord0 + d * radius * 0.72 * px).a;
    }
    float a = clamp(near * 0.4 + far / 32.0 * 1.1, 0.0, 1.0);
    fragColor = vec4(color.rgb, 1.0) * color.a * a * qt_Opacity;
}

#version 440
// Motion blur along x (FlowLens at speed): the source averaged over
// `amount` of its width, centred on each pixel.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float amount;     // the smear's length, as a fraction of the width
};
layout(binding = 1) uniform sampler2D source;

void main() {
    vec4 sum = vec4(0.0);
    float total = 0.0;
    for (int i = 0; i < 32; i++) {
        float f = float(i) / 31.0 - 0.5;           // -0.5 .. 0.5
        float w = 1.0 - abs(f) * 1.2;              // heavier in the middle
        sum += texture(source, qt_TexCoord0 + vec2(f * amount, 0.0)) * w;
        total += w;
    }
    fragColor = sum / total * qt_Opacity;
}

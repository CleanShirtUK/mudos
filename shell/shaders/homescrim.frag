#version 440
// Home's readability light: two dark washes at an angle behind the words on
// the hero art, one from the top left (the title and facts) and one from the
// right (the description), fading out towards the middle and the cards.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float aspect;     // width / height
    float strength;   // darkest alpha
    float split;      // where the two washes meet, 0..1 across
};

void main() {
    vec2 p = vec2(qt_TexCoord0.x * aspect, qt_TexCoord0.y);
    // From the top left, falling away along a diagonal.
    float tl = dot(p, normalize(vec2(1.0, 0.55))) / (aspect * 0.62);
    float left = 1.0 - smoothstep(0.15, 1.0, tl);
    // From the right edge, leaning the other way.
    vec2 q = vec2((1.0 - qt_TexCoord0.x) * aspect, qt_TexCoord0.y);
    float tr = dot(q, normalize(vec2(1.0, -0.35))) / (aspect * 0.5) + 0.12;
    float right = 1.0 - smoothstep(0.1, 1.0, tr);
    float a = max(left, right * 0.95) * strength;
    // Gone by the cards.
    a *= 1.0 - smoothstep(0.62, 0.86, qt_TexCoord0.y);
    fragColor = vec4(0.0, 0.0, 0.0, a) * qt_Opacity;
}

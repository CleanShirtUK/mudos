#version 440
// A picture in the eight colours of a teletext set: each channel on or off,
// with an ordered dither so shades become patterns of dots.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float cols;
    float rows;
};
layout(binding = 1) uniform sampler2D source;

float bayer(vec2 p) {
    int x = int(mod(p.x, 4.0)), y = int(mod(p.y, 4.0));
    int m[16] = int[16](0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5);
    return (float(m[y * 4 + x]) + 0.5) / 16.0;
}

void main() {
    vec2 cell = floor(qt_TexCoord0 * vec2(cols, rows));
    vec2 uv = (cell + 0.5) / vec2(cols, rows);
    vec4 c = texture(source, uv);
    // A gentle dither (thresholds near the middle): flat areas stay solid,
    // only real shades break into dots. Colours pushed apart first.
    float t = 0.5 + (bayer(cell) - 0.5) * 0.55;
    vec3 s = clamp((c.rgb - vec3(dot(c.rgb, vec3(0.333)))) * 1.6 + vec3(dot(c.rgb, vec3(0.333))), 0.0, 1.0);
    vec3 q = step(vec3(t), s);
    fragColor = vec4(q, 1.0) * c.a * qt_Opacity;
}

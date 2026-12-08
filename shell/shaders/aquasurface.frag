#version 440
// Window materials, drawn rather than tiled: fine horizontal pinstripes
// (mode 0) or brushed metal (mode 1): streaks of slightly lighter and darker
// metal running across, lighter at the top.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float mode;
    float w;
    float h;
};

float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    vec3 c;
    if (mode < 0.5) {
        float stripe = mod(floor(px.y / 2.0), 2.0);
        c = mix(vec3(0.918), vec3(0.957), stripe);
    } else {
        float y = floor(px.y);
        float n = (hash(vec2(floor(px.x / 220.0), y)) - 0.5) * 0.05
                + (hash(vec2(floor(px.x / 41.0) + 7.0, y)) - 0.5) * 0.04
                + (hash(vec2(3.0, y)) - 0.5) * 0.06;
        c = mix(vec3(0.83), vec3(0.67), qt_TexCoord0.y) + n;
    }
    fragColor = vec4(c, 1.0) * qt_Opacity;
}

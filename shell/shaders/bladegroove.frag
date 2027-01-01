#version 440
// A line cut down the right of a list, curling into the chosen row's corners
// and fading out towards both ends of the list (BladeGroove).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float w;
    float h;
    float from;
    float to;
    float open;
};
// Distance to the top right corner of a box whose corner is at (x, 0), rounded.
float corner(vec2 p, float R) {
    vec2 q = p + vec2(R);
    return length(max(q, vec2(0.0))) + min(max(q.x, q.y), 0.0) - R;
}
float line(float d, float wide) { return 1.0 - smoothstep(wide - 0.8, wide + 0.8, abs(d)); }
void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    float x = px.x - (w - 6.0);
    float R = 16.0, d, fade;
    if (open < 0.5) { d = x; fade = smoothstep(0.0, 60.0, px.y) * smoothstep(0.0, 120.0, h - px.y); }
    else if (px.y > (from + to) * 0.5) { d = corner(vec2(x, to - px.y), R); fade = smoothstep(h - to > 260.0 ? 300.0 : h - to, 0.0, px.y - to); }
    else { d = corner(vec2(x, px.y - from), R); fade = smoothstep(from > 260.0 ? 300.0 : from, 0.0, from - px.y); }
    if (open > 0.5 && px.y > from + 2.0 && px.y < to - 2.0) { fragColor = vec4(0.0); return; }
    float ink = line(d, 1.4) * 0.48 * fade, lit = line(d - 2.6, 0.9) * 0.34 * fade;
    fragColor = vec4(vec3(lit), ink + lit) * qt_Opacity;
}

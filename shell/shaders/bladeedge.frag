#version 440
// One blade seen edge on: a curved sheet of brushed metal (or the open
// blade's colour) whose inner edge bows towards the middle of the screen,
// with a rounded channel cut into it for its name, casting a soft shadow on
// what lies inside it. The item reaches past the screen on the outer side.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 tint;
    float w;
    float h;
    float side;       // 0: a left blade (inner edge to the right), 1: right
    float strip;      // the visible width of one blade
    float bulge;      // how far the middle of the edge bows in
    float shadowW;    // room for the shadow inside the edge
    float grooveTop;  // where the channel starts, px from the top
    float g0;         // the channel, as fractions of strip in from the edge
    float g1;
    float coloured;   // 1: the open blade's own edge (a raised, lit channel)
};

float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    if (side > 0.5) px.x = w - px.x;
    float t = (px.y - h * 0.5) / (h * 0.5);
    float edge = w - shadowW - bulge * t * t;
    float d = edge - px.x;                     // depth into the blade from its edge

    if (d < 0.0) {                             // the shadow it casts
        float a = 0.42 * exp(d / (shadowW * 0.32));
        fragColor = vec4(0.0, 0.0, 0.0, a) * qt_Opacity;
        return;
    }
    float u = d / strip;
    // a sheet curving away: lit across its middle, falling off to both sides
    float cyl = 0.80 + 0.26 * sin(clamp(u, 0.0, 1.0) * 3.14159);
    if (u > 1.0) cyl = 0.80 + 0.06 * sin(u * 2.1);
    float vg = 1.10 - 0.24 * (px.y / h);
    // brushed: fine streaks running down the blade
    float grain = hash(vec2(floor(px.x * 1.3), 0.0)) * 0.6 + hash(vec2(floor(px.x * 1.3), floor(px.y / 9.0))) * 0.4;
    vec3 c = tint.rgb * cyl * vg * (0.965 + 0.07 * grain * (1.0 - coloured * 0.6));

    // the channel with the name in it
    float gc = (g0 + g1) * 0.5 * strip, gw = (g1 - g0) * 0.5 * strip;
    float capY = grooveTop + gw;
    float dist = px.y >= capY ? abs(d - gc) - gw : length(vec2(d - gc, px.y - capY)) - gw;
    if (dist < 0.0) {
        c *= coloured > 0.5 ? 1.16 : 0.90;
        c += coloured > 0.5 ? vec3(0.05) : vec3(0.0);
        float rim = smoothstep(-6.0, 0.0, dist);
        bool lit = (d < gc) && px.y > capY;    // the side facing the light
        c += vec3(lit ? 0.16 : -0.14) * rim;
    } else {
        c += vec3(0.20) * exp(-dist * dist / 3.0) * 0.6;   // the lip round it
    }
    // the edge itself: a bright rim just inside, a dark line on it
    c += vec3(1.0) * exp(-pow((d - 4.0) / 2.2, 2.0)) * 0.42;
    c *= 1.0 - 0.45 * smoothstep(2.2, 0.0, d);
    float a = clamp(d * 1.2, 0.0, 1.0);
    vec4 shadow = vec4(0.0, 0.0, 0.0, 0.42);
    fragColor = mix(shadow, vec4(c, 1.0), a) * qt_Opacity;
}

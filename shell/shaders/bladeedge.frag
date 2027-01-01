#version 440
// A blade seen edge on, standing beside the open one: a strip of bright metal
// bowing towards the middle of the screen, turning away into shadow at its
// inner side, with a tab let into it for its name. The tab starts at a notch
// (`tabTop`) and tapers off into the edge below `tabEnd`. The open blade's own
// is its colour.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 tint;        // the tab
    vec4 glow;        // what the metal reflects, towards the foot
    float w;
    float h;
    float side;       // 0: standing at the left (inner side to the right), 1: right
    float strip;
    float bulge;
    float shadowW;    // room for the shadow it casts inwards
    float tabTop;
    float tabEnd;
    float coloured;
    float alone;      // 1: only the strip (a sheet's own edge), clear beyond it
};

float at(float v, float p, float wide) { float x = (v - p) / wide; return exp(-x * x); }

// How far across the strip the tab reaches, at y.
float tabOut(float y) {
    float up = smoothstep(tabTop - 15.0, tabTop + 9.0, y);
    float down = 1.0 - smoothstep(tabEnd, tabEnd + 130.0, y);
    return strip * (0.07 + 0.77 * up * down);
}

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    if (side > 0.5) px.x = w - px.x;
    float t = (px.y - h * 0.5) / (h * 0.5);
    float edge = w - shadowW - bulge * t * t;
    float d = edge - px.x;                 // in from its inner side
    float cover = smoothstep(-0.9, 0.9, d);
    float shade = 0.46 * exp(min(d, 0.0) / (shadowW * 0.36));
    if (cover <= 0.001) { fragColor = vec4(0.0, 0.0, 0.0, shade) * qt_Opacity; return; }
    float u = d / strip;

    float low = smoothstep(0.5, 1.0, px.y / h);
    vec3 metal = vec3(0.90, 0.90, 0.905) - 0.05 * low;
    metal = mix(metal, glow.rgb, 0.13 * low);
    // past the strip: the sheet lying behind
    vec3 behind = mix(vec3(0.80), vec3(0.64), smoothstep(strip * 3.0, 0.0, d - strip)) ;
    behind = mix(behind, vec3(0.84), smoothstep(0.62, 1.0, px.y / h));

    vec3 c = metal;
    float lim = tabOut(px.y);
    float slope = (tabOut(px.y + 1.0) - tabOut(px.y - 1.0)) * 0.5;
    float dist = (lim - d) * inversesqrt(1.0 + slope * slope);    // > 0: on the tab
    vec3 tab = tint.rgb;
    float along = clamp((px.y - tabTop) / max(1.0, tabEnd - tabTop), 0.0, 1.0);
    if (coloured > 0.5) {
        tab = mix(tab, vec3(1.0), 0.42 * smoothstep(52.0, 46.0, px.y - tabTop) * smoothstep(-20.0, 10.0, px.y - tabTop));
        tab = mix(tab, vec3(1.0), 0.20 + 0.28 * smoothstep(tabEnd - 30.0, tabEnd + 10.0, px.y));
        tab += 0.10 * at(u, 0.5, 0.25);
    } else tab = mix(tab, metal, 0.50 * along + 0.25 * smoothstep(0.9, 1.0, along));
    c = mix(c, tab, smoothstep(-0.9, 0.9, dist));
    c *= 1.0 - 0.50 * at(dist, 0.0, 1.3);              // the line round it
    c += 0.16 * at(dist, -2.6, 1.3);
    // rolled over into shadow at its inner side, bright along its outer one
    float roll = coloured > 0.5 ? 0.30 : 0.52;
    c *= 1.0 - roll * exp(-max(d, 0.0) / (strip * 0.13));
    c += 0.10 * at(u, 0.96, 0.05);
    c *= 1.0 - 0.30 * at(d, strip, 1.6);
    float keep = 1.0;
    if (alone > 0.5) keep = 1.0 - smoothstep(-0.9, 0.9, d - strip);
    else c = mix(c, behind, smoothstep(-0.9, 0.9, d - strip));
    vec4 blade = vec4(c, 1.0) * keep;
    if (alone > 0.5) blade = mix(vec4(0.0, 0.0, 0.0, 0.34 * exp(-max(d - strip, 0.0) / 9.0)), blade, keep);
    fragColor = mix(vec4(0.0, 0.0, 0.0, shade), blade, cover) * qt_Opacity;
}

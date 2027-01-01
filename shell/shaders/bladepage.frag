#version 440
// The face of an open blade: coloured plastic with a pool of light turning
// round its middle, a paler body, and a darker band across its top and foot
// whose corners curl into the blade's sides. Its two sides bow (`leftBow`,
// `rightBow`: how far the ends stand from the middle, outwards negative on the
// left). Outside them it is clear, with a soft shadow. `lip`: the silver edge a
// blade leads with as it turns (-1 on its left side, 1 on its right).
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec4 tint;
    float w;
    float h;
    float sideL;
    float sideR;
    float leftBow;
    float rightBow;
    float headY;
    float footY;
    float bands;      // 0: none yet (a blade still turning)
    float swirl;      // 0: a plain sheet (the in-game menu's metal)
    float pale;       // 1: turned right away from the light
    float lip;
    float centre;     // the middle of the light, across the screen
};

float glowBand(float v, float at, float wide) { float x = (v - at) / wide; return exp(-x * x); }

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    float t = (px.y - h * 0.5) / (h * 0.5);
    float xl = sideL + leftBow * t * t, xr = sideR + rightBow * t * t;
    float inL = px.x - xl, inR = xr - px.x;
    float side = min(inL, inR);
    float cover = smoothstep(-0.9, 0.9, side);
    float shade = 0.40 * exp(min(side, 0.0) / 12.0);
    if (cover <= 0.001) { fragColor = vec4(0.0, 0.0, 0.0, shade) * qt_Opacity; return; }

    vec2 q = vec2((px.x - centre) / h, (px.y - h * 0.47) / h);
    vec3 c = mix(tint.rgb, vec3(1.0), 0.15 * swirl);
    vec3 light = mix(c, vec3(1.0), 0.13) * 1.05;
    vec3 deep = pow(c, vec3(1.20)) * 0.97;      // darker, and no less coloured
    // A pool of light: dim in the middle, bright in a ring round it.
    float ang = atan(q.y * 1.5, q.x);
    float r = length(q * vec2(1.0, 1.55)) + 0.045 * sin(ang * 2.0 + 0.9) + 0.02 * sin(ang * 3.0 - 1.2);
    float ring = glowBand(r, 0.50, 0.24);
    // Long curved streaks, off to the upper left.
    vec2 s = q - vec2(-0.05, 1.25);
    float sr = length(s * vec2(0.95, 1.0));
    float streak = glowBand(sr, 1.56, 0.022) + 0.7 * glowBand(sr, 1.64, 0.014) + 0.55 * glowBand(sr, 1.71, 0.03);
    streak *= smoothstep(0.1, -0.75, q.x) * smoothstep(0.5, -0.35, q.y);
    vec3 col = mix(deep, light, clamp(ring * 0.85 + 0.12, 0.0, 1.0));
    col += light * streak * 0.20;
    col = mix(c * 0.97 + 0.01, col, swirl);

    // The bands.
    float R = 40.0;
    vec2 k = vec2(R - side, 0.0);
    float dh = headY - px.y, df = px.y - footY;
    float d = max(dh, df);                       // into a band
    float corner = side < R && d < R ? R - length(vec2(R - side, R - d)) : d;
    float band = smoothstep(-0.9, 0.9, corner) * bands;
    vec3 body = mix(col, vec3(0.80), 0.13 * bands);
    body += 0.10 * bands * (glowBand(px.y, headY, 190.0) * 0.7 + glowBand(px.y, footY, 120.0) * 0.5) * (0.5 + 0.5 * swirl);
    float up = clamp(1.0 - px.y / max(1.0, headY), 0.0, 1.0), down = clamp((px.y - footY) / max(1.0, h - footY), 0.0, 1.0);
    vec3 dark = mix(pow(col, vec3(1.90)) * 0.84, vec3(0.33, 0.345, 0.335), 1.0 - swirl);
    vec3 bar = dh > df ? mix(dark, mix(dark, vec3(0.80), 0.34), up * up)
                       : mix(dark * 1.03, mix(dark, vec3(0.62), 0.16), down);
    bar *= 1.0 - 0.28 * glowBand(d, 0.0, 9.0);
    col = mix(body, bar, band);
    // A fine dark line where they meet, and light under it.
    col *= 1.0 - 0.42 * bands * glowBand(corner, 0.5, 1.5);
    col += 0.16 * bands * glowBand(corner, -3.0, 1.6);

    // Rounded over at its sides.
    col *= 1.0 - 0.34 * exp(-side / 9.0);
    col += 0.10 * glowBand(side, 15.0, 5.0);

    // Turning: pale above, dark below; then the silver edge it leads with.
    vec3 away = mix(vec3(0.90, 0.89, 0.86), vec3(0.20, 0.19, 0.18), smoothstep(0.62, 1.0, px.y / h));
    col = mix(col, away, pale * 0.62);
    if (abs(lip) > 0.5) {
        float e = (lip < 0.0 ? inL : inR);
        float on = smoothstep(56.0, 50.0, e);
        float lum = 0.80 + 0.14 * sin(clamp(e / 54.0, 0.0, 1.0) * 3.14159) - 0.30 * smoothstep(40.0, 54.0, e);
        col = mix(col, mix(vec3(lum), c, 0.10), on);
    }
    fragColor = vec4(mix(vec3(0.0), col, cover), mix(shade, 1.0, cover)) * qt_Opacity;
}

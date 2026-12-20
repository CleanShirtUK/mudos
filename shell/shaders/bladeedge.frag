#version 440
// One blade seen edge on: a curved sheet of brushed metal (or the open
// blade's colour) whose inner edge bows towards the middle of the screen,
// with a rounded channel cut into it for its name, casting a soft shadow on
// what lies inside it. Uses analytic fwidth() anti-aliasing on both the outer
// curve and the inner groove so every curve stays razor smooth at any scale.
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
    float clipInner;  // 1: paint only the strip; the sheet it edges shows through
                      // beside it, meeting it along the same curve (OBS-03)
};

float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }

float smoothNoise1(float x, float seed) {
    float i = floor(x);
    float f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    return mix(hash(vec2(i, seed)), hash(vec2(i + 1.0, seed)), f);
}

float smoothNoise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash(i);
    float b = hash(i + vec2(1.0, 0.0));
    float c = hash(i + vec2(0.0, 1.0));
    float d = hash(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void main() {
    vec2 px = qt_TexCoord0 * vec2(w, h);
    if (side > 0.5) px.x = w - px.x;

    float halfH = max(1.0, h * 0.5);
    float t = (px.y - halfH) / halfH;
    float edge = w - shadowW - bulge * t * t;
    float d = edge - px.x;                     // horizontal depth into blade from edge

    // Exact perpendicular distance to the parabolic outer edge for uniform AA
    float slope = -2.0 * bulge * t / halfH;
    float invNorm = inversesqrt(1.0 + slope * slope);
    float dPerp = d * invNorm;
    float edgeFW = max(fwidth(dPerp), 0.9);
    float bladeMask = smoothstep(-edgeFW, edgeFW, dPerp);

    // Shadow cast onto the area beside the blade
    float shadowAlpha = 0.42 * exp(min(dPerp, 0.0) / max(1.0, shadowW * 0.34));
    vec4 shadowCol = vec4(0.0, 0.0, 0.0, shadowAlpha);

    if (bladeMask <= 0.0005) {
        fragColor = shadowCol * qt_Opacity;
        return;
    }

    float dClamped = max(d, 0.0);
    float u = dClamped / max(1.0, strip);

    // Curved metallic cylinder shading
    float cyl = u <= 1.0
        ? (0.80 + 0.26 * sin(u * 3.14159265))
        : (0.80 + 0.06 * sin(u * 2.1));
    float vg = 1.10 - 0.24 * (px.y / max(1.0, h));

    // Smooth brushed metal streaks (continuous noise, zero subpixel shimmer)
    float grain = smoothNoise1(px.x * 0.65, 1.7) * 0.65
                + smoothNoise2(vec2(px.x * 0.65, px.y / 14.0)) * 0.35;
    vec3 c = tint.rgb * cyl * vg * (0.968 + 0.064 * grain * (1.0 - coloured * 0.6));

    // Anti-aliased recessed/lit channel with rounded top cap
    float gc = (g0 + g1) * 0.5 * strip;
    float gw = max(1.0, (g1 - g0) * 0.5 * strip);
    float capY = grooveTop + gw;
    float dist = px.y >= capY
        ? abs(dClamped - gc) - gw
        : length(vec2(dClamped - gc, px.y - capY)) - gw;
    float grooveFW = max(fwidth(dist), 0.9);
    float inGroove = 1.0 - smoothstep(-grooveFW, grooveFW, dist);

    // Inner channel colour + smooth directional bevel shading (no hard seam at capY)
    vec3 innerCol = c * (coloured > 0.5 ? 1.16 : 0.90) + (coloured > 0.5 ? vec3(0.05) : vec3(0.0));
    float rim = smoothstep(-6.5, 0.0, dist);
    float sideLight = mix(-0.14, 0.16, smoothstep(-gw * 0.35, gw * 0.35, gc - dClamped));
    float capBlend = smoothstep(capY - gw * 0.5, capY + 6.0, px.y);
    innerCol += vec3(mix(-0.10, sideLight, capBlend)) * rim;

    // Outer lip highlight smoothly blended outside the groove
    vec3 outerCol = c + vec3(0.20) * exp(-max(dist, 0.0) * max(dist, 0.0) / 4.0) * 0.58;
    c = mix(outerCol, innerCol, inGroove);

    // Outer blade bevel: bright highlight just inside, subtle dark contour on the curve
    float dPerpPos = max(dPerp, 0.0);
    c += vec3(1.0) * exp(-pow((dPerpPos - 4.0) / 2.4, 2.0)) * 0.40;
    c *= 1.0 - 0.38 * smoothstep(2.4, 0.0, dPerpPos);

    // Clipped to its strip: its inner boundary is the outer curve moved in by
    // `strip`, anti-aliased like it, with a crease along it and a soft
    // contact shadow on the sheet just inside, so the two meet as one curve
    // and never as a straight slab.
    vec4 bladeCol = vec4(c, 1.0);
    if (clipInner > 0.5) {
        float dIn = (strip - d) * invNorm;     // > 0 inside the strip
        float inFW = max(fwidth(dIn), 0.9);
        float stripMask = smoothstep(-inFW, inFW, dIn);
        bladeCol.rgb *= 1.0 - 0.30 * smoothstep(3.0, 0.0, max(dIn, 0.0));
        bladeCol.rgb += vec3(0.16) * exp(-pow((dIn - 4.5) / 1.8, 2.0));
        vec4 contact = vec4(0.0, 0.0, 0.0, 0.30 * exp(min(dIn, 0.0) / 7.0));
        bladeCol = mix(contact, bladeCol, stripMask);
    }
    // Smooth pre-multiplied blend between cast shadow and blade surface
    fragColor = mix(shadowCol, bladeCol, bladeMask) * qt_Opacity;
}

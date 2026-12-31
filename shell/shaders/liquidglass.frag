#version 440
// Liquid glass: a slab with a rounded outline whose curved rim bends what is
// behind it, splits its colours a little at the edge, frosts it and catches the light on both rims. What is behind is the scene
// texture, read at this pixel's place on the screen.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;         // the glass, in item pixels
    vec2 screen;       // the framebuffer, in pixels
    float flipY;       // 1 where the framebuffer's origin is at the bottom
    float radius;
    float bevel;       // width of the curved rim
    float refraction;  // how far the rim bends light, item pixels
    float aberration;  // how far the colours split, 0..1
    float frost;       // blur radius, item pixels
    float shine;       // rim light
    vec4 tint;
    float mapped;      // 1: the scene covers an item (a panel, the stage), not the screen
    vec2 offset;       // where the glass is on that item, item pixels
    vec2 areaSize;     // that item, item pixels
    vec2 span;         // the glass, in that item's pixels
    float hollow;      // >0: only a rim this wide is glass (a ring), item pixels
};
layout(binding = 1) uniform sampler2D scene;

float box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + r;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

vec3 frosted(vec2 uv, vec2 px) {
    vec3 c = texture(scene, uv).rgb * 0.2;
    for (int i = 0; i < 8; i++) {
        float a = float(i) * 0.7853982;
        c += texture(scene, uv + vec2(cos(a), sin(a)) * px * frost).rgb * 0.1;
    }
    return c;
}

void main() {
    // Framebuffer pixels per item pixel, as drawn (whatever it is scaled by).
    vec2 at = qt_TexCoord0 * size;
    vec2 pxScale = 1.0 / max(vec2(length(vec2(dFdx(at.x), dFdy(at.x))), length(vec2(dFdx(at.y), dFdy(at.y)))), vec2(1e-4));
    vec2 p = qt_TexCoord0 * size - size * 0.5;
    float r = min(radius, min(size.x, size.y) * 0.5);
    float d = box(p, size * 0.5, r);
    if (d > 1.0) { fragColor = vec4(0.0); return; }
    float aa = clamp(0.5 - d, 0.0, 1.0);
    if (hollow > 0.0) {
        if (-d > hollow + 1.0) { fragColor = vec4(0.0); return; }
        aa *= clamp(hollow + d + 0.5, 0.0, 1.0);
    }

    vec2 e = vec2(0.75, 0.0);
    vec2 g = vec2(box(p + e.xy, size * 0.5, r) - box(p - e.xy, size * 0.5, r),
                            box(p + e.yx, size * 0.5, r) - box(p - e.yx, size * 0.5, r));
    vec2 n = g / max(length(g), 1e-3);                     // none along the middle, where the sides meet
    float depth = clamp(-d / max(bevel, 1.0), 0.0, 1.0);   // 0 at the rim, 1 past the curve
    float bend = pow(1.0 - depth, 2.2);

    vec2 uv, px;                                            // px: one item pixel, in uv
    if (mapped > 0.5) {
        uv = (offset + qt_TexCoord0 * span) / areaSize;
        px = span / max(size, vec2(1.0)) / areaSize;
    } else {
        vec2 fc = gl_FragCoord.xy;
        if (flipY > 0.5) fc.y = screen.y - fc.y;
        uv = fc / screen;
        px = pxScale / screen;
    }
    vec2 shift = -n * bend * refraction * px;               // the rim magnifies inwards
    vec2 split = n * bend * aberration * refraction * 0.45 * px;

    vec3 col;
    col.r = frosted(uv + shift - split, px).r;
    col.g = frosted(uv + shift, px).g;
    col.b = frosted(uv + shift + split, px).b;

    col = mix(col, tint.rgb, tint.a);
    col = col * 1.04 + 0.025 + bend * 0.06;                 // glass gathers light

    vec2 light = normalize(vec2(-0.55, -0.85));
    float rim = exp(-pow((d + 1.6) / 1.4, 2.0));
    float face = max(dot(n, light), 0.0);
    float back = max(-dot(n, light), 0.0);
    col += vec3(1.0) * rim * shine * (0.25 + 0.95 * pow(face, 1.5) + 0.5 * pow(back, 2.0));
    col += vec3(1.0) * bend * shine * 0.10 * pow(face, 2.0);

    fragColor = vec4(col, 1.0) * aa * qt_Opacity;
}

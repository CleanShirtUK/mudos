#version 440
// Rounded.qml: its content clipped to the theme's corner (rounded at
// `radius`, or cut at 45° by `cut`), the edge soft over one pixel, with
// MultiEffect's saturation (-1 grey) and brightness, in one pass: no mask
// layer of its own.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    vec2 size;          // in pixels
    float radius;
    float cut;          // > 0: chamfered corners instead of round
    float saturation;
    float brightness;
};
layout(binding = 1) uniform sampler2D source;

void main() {
    vec4 c = texture(source, qt_TexCoord0);
    vec2 p = qt_TexCoord0 * size;
    vec2 q = min(p, size - p);                       // distance in from the nearest sides
    float inside;
    if (cut > 0.0) {
        // In past the 45° cut: x + y >= cut, near a corner.
        inside = clamp(q.x + q.y - cut + 0.5, 0.0, 1.0);
    } else {
        float r = min(radius, 0.5 * min(size.x, size.y));
        vec2 d = max(vec2(r) - q, 0.0);              // into the corner's square
        float dist = length(d) - r;                  // < 0 inside the curve
        inside = (q.x < r && q.y < r) ? clamp(0.5 - dist, 0.0, 1.0) : 1.0;
    }
    float grey = dot(c.rgb, vec3(0.299, 0.587, 0.114));
    c.rgb = mix(vec3(grey), c.rgb, 1.0 + saturation);
    c.rgb += brightness * c.a;
    fragColor = c * inside * qt_Opacity;
}

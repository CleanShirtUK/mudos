#version 440
// A line cut across a page: dark, with light caught under it (BladeRule).
// Snapped to the screen's own pixels, so every line is as thick as the next
// whatever the screen's scale and wherever in a list it falls.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float h;
    float at;         // where it starts, in an item `h` high
    float strength;
};
void main() {
    float y = qt_TexCoord0.y * h;
    float px = max(fwidth(y), 0.0001);              // one pixel of the screen
    float row = floor((y - at) / px + 0.63);        // whole pixels from its top (0.63: never a tie)
    float dark = max(1.0, floor(2.0 / px + 0.25)), lit = max(1.0, floor(1.0 / px + 0.25));
    fragColor = (row < 0.0 || row >= dark + lit ? vec4(0.0)
               : row < dark ? vec4(0.0, 0.0, 0.0, 0.36) : vec4(0.34)) * strength * qt_Opacity;
}

#version 440
// Made by longboard/tools/wallpaper-shader.py from the shell's own wallpaper shader. Edit that one.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(binding = 1) uniform sampler2D u_source1;
layout(binding = 2) uniform sampler2D u_source2;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float effect;
    float u_sourceKind1;
    float u_sourceKind2;
    vec4 u_sourceColor1;
    vec4 u_sourceColor2;
    float u_progress;
    float u_imageWidth1;
    float u_imageHeight1;
    float u_imageWidth2;
    float u_imageHeight2;
    vec4 u_fillColor;
    float u_fillMode;
    float u_screenWidth;
    float u_screenHeight;
    vec2 u_spanOffset;
    vec2 u_spanMonitorSize;
    vec2 u_spanTotalSize;
    float u_direction;
    float u_smoothness;
    float u_centerX;
    float u_centerY;
    float u_aspectRatio;
    float u_stripeCount;
    float u_angle;
    float u_cellSize;
};
vec4 color;


vec2 calculateWallpaperUV(vec2 uv, float imgWidth, float imgHeight) {
    vec2 transformedUV = uv;

    if (u_fillMode < 0.5) {
        vec2 screenPixel = uv * vec2(u_screenWidth, u_screenHeight);
        vec2 imageOffset = (vec2(u_screenWidth, u_screenHeight) - vec2(imgWidth, imgHeight)) * 0.5;
        vec2 imagePixel = screenPixel - imageOffset;
        transformedUV = imagePixel / vec2(imgWidth, imgHeight);
    } else if (u_fillMode < 1.5) {
        float scale = max(u_screenWidth / imgWidth, u_screenHeight / imgHeight);
        vec2 scaledImageSize = vec2(imgWidth, imgHeight) * scale;
        vec2 offset = (scaledImageSize - vec2(u_screenWidth, u_screenHeight)) / scaledImageSize;
        transformedUV = uv * (vec2(1.0) - offset) + offset * 0.5;
    } else if (u_fillMode < 2.5) {
        float scale = min(u_screenWidth / imgWidth, u_screenHeight / imgHeight);
        vec2 scaledImageSize = vec2(imgWidth, imgHeight) * scale;
        vec2 offset = (vec2(u_screenWidth, u_screenHeight) - scaledImageSize) * 0.5;
        vec2 screenPixel = uv * vec2(u_screenWidth, u_screenHeight);
        vec2 imagePixel = (screenPixel - offset) / scale;
        transformedUV = imagePixel / vec2(imgWidth, imgHeight);
    } else if (u_fillMode < 3.5) {
        // Stretch uses the output UV unchanged.
    } else if (u_fillMode < 4.5) {
        vec2 screenPixel = uv * vec2(u_screenWidth, u_screenHeight);
        transformedUV = screenPixel / vec2(imgWidth, imgHeight);
    } else if (u_spanTotalSize.x <= 0.0 || u_spanTotalSize.y <= 0.0) {
        float scale = max(u_screenWidth / imgWidth, u_screenHeight / imgHeight);
        vec2 scaledImageSize = vec2(imgWidth, imgHeight) * scale;
        vec2 offset = (scaledImageSize - vec2(u_screenWidth, u_screenHeight)) / scaledImageSize;
        transformedUV = uv * (vec2(1.0) - offset) + offset * 0.5;
    } else {
        vec2 imageSize = vec2(imgWidth, imgHeight);
        float scale = max(u_spanTotalSize.x / imageSize.x, u_spanTotalSize.y / imageSize.y);
        vec2 scaledImageSize = imageSize * scale;
        vec2 desktopPixel = u_spanOffset + uv * u_spanMonitorSize;
        vec2 imagePixel = desktopPixel + (scaledImageSize - u_spanTotalSize) * 0.5;
        transformedUV = imagePixel / scaledImageSize;
    }

    return transformedUV;
}

bool wallpaperUVOutside(vec2 uv) {
    return uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0;
}

vec4 sampleWithFillMode(sampler2D tex, vec2 uv, float imgWidth, float imgHeight) {
    vec2 transformedUV = calculateWallpaperUV(uv, imgWidth, imgHeight);

    if (u_fillMode > 3.5 && u_fillMode < 4.5) {
        // Repeat binds the textures with GL_REPEAT; fract() here would break mip selection at tile edges.
        return textureGrad(tex, fract(transformedUV), dFdx(transformedUV), dFdy(transformedUV));
    }

    if (wallpaperUVOutside(transformedUV)) {
        return u_fillColor;
    }

    return texture(tex, transformedUV);
}

vec4 sampleSource(sampler2D tex, vec2 uv, float imgWidth, float imgHeight, float sourceKind, vec4 sourceColor) {
    if (sourceKind > 0.5) {
        return sourceColor;
    }
    return sampleWithFillMode(tex, uv, imgWidth, imgHeight);
}

void fade() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);
    color = mix(color1, color2, u_progress);
}

void wipe() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);
    float extendedProgress = u_progress * (1.0 + 2.0 * mappedSmoothness) - mappedSmoothness;
    float edge = 0.0;
    float factor = 0.0;

    if (u_direction < 0.5) {
        edge = 1.0 - extendedProgress;
        factor = smoothstep(edge - mappedSmoothness, edge + mappedSmoothness, uv.x);
        color = mix(color1, color2, factor);
    }
    else if (u_direction < 1.5) {
        edge = extendedProgress;
        factor = smoothstep(edge - mappedSmoothness, edge + mappedSmoothness, uv.x);
        color = mix(color2, color1, factor);
    }
    else if (u_direction < 2.5) {
        edge = 1.0 - extendedProgress;
        factor = smoothstep(edge - mappedSmoothness, edge + mappedSmoothness, uv.y);
        color = mix(color1, color2, factor);
    }
    else {
        edge = extendedProgress;
        factor = smoothstep(edge - mappedSmoothness, edge + mappedSmoothness, uv.y);
        color = mix(color2, color1, factor);
    }
}

void disc() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);

    vec2 center = vec2(u_centerX, u_centerY);
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);
    vec2 aspectCenter = vec2(center.x * u_aspectRatio, center.y);
    float dist = distance(aspectUV, aspectCenter);

    // Calculate max distance to corners
    float maxDist = 0.0;
    maxDist = max(maxDist, distance(aspectCenter, vec2(0.0, 0.0)));
    maxDist = max(maxDist, distance(aspectCenter, vec2(u_aspectRatio, 0.0)));
    maxDist = max(maxDist, distance(aspectCenter, vec2(0.0, 1.0)));
    maxDist = max(maxDist, distance(aspectCenter, vec2(u_aspectRatio, 1.0)));

    float radius = u_progress * (maxDist + 2.0 * mappedSmoothness) - mappedSmoothness;
    float factor = smoothstep(radius - mappedSmoothness, radius + mappedSmoothness, dist);
    color = mix(color2, color1, factor);
}

void stripes() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.3, u_smoothness * u_smoothness);

    float rad = radians(u_angle);
    float cosA = cos(rad);
    float sinA = sin(rad);
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);

    float stripeCoord = aspectUV.x * cosA + aspectUV.y * sinA;
    float perpCoord = -aspectUV.x * sinA + aspectUV.y * cosA;

    float totalStripes = u_stripeCount;
    float maxStripeCoord = u_aspectRatio * abs(cosA) + abs(sinA);
    float stripeWidth = maxStripeCoord / totalStripes;

    float stripePos = stripeCoord / stripeWidth;
    float stripeIndex = floor(stripePos);
    float isOdd = mod(stripeIndex, 2.0);

    float maxPerp = u_aspectRatio * abs(sinA) + abs(cosA);
    float normalizedPerp = perpCoord / maxPerp;

    float delay = abs(normalizedPerp) * 0.3;
    float localProgress = clamp((u_progress - delay) / (1.0 - delay), 0.0, 1.0);

    float edge;
    float localFrac = fract(stripePos);
    float factor;
    if (isOdd > 0.5) {
        edge = mix(1.0 + mappedSmoothness, -mappedSmoothness, localProgress);
        factor = smoothstep(edge - mappedSmoothness, edge + mappedSmoothness, localFrac);
        color = mix(color1, color2, factor);
    } else {
        edge = mix(-mappedSmoothness, 1.0 + mappedSmoothness, localProgress);
        factor = smoothstep(edge - mappedSmoothness, edge + mappedSmoothness, localFrac);
        color = mix(color2, color1, factor);
    }
}

void zoom() {
    vec2 uv = qt_TexCoord0;

    float zoom = 0.15;

    // Old image zooms in (grows toward viewer) while fading out
    float scale1 = 1.0 + zoom * u_progress;
    vec2 uv1 = (uv - 0.5) / scale1 + 0.5;

    // New image arrives slightly zoomed in, returns to normal scale while fading in
    float scale2 = 1.0 + zoom * (1.0 - u_progress);
    vec2 uv2 = (uv - 0.5) / scale2 + 0.5;

    vec4 color1 = sampleSource(u_source1, uv1, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv2, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    color = mix(color1, color2, u_progress);
}

vec2 hexRound(float q, float r) {
    float x = q;
    float z = r;
    float y = -x - z;

    float rx = floor(x + 0.5);
    float ry = floor(y + 0.5);
    float rz = floor(z + 0.5);

    float dx = abs(rx - x);
    float dy = abs(ry - y);
    float dz = abs(rz - z);

    if (dx > dy && dx > dz) {
        rx = -ry - rz;
    } else if (dy > dz) {
        ry = -rx - rz;
    } else {
        rz = -rx - ry;
    }

    return vec2(rx, rz);
}

void honeycomb() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);

    float size = u_cellSize;
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);

    float q = (aspectUV.x * (2.0 / 3.0)) / size;
    float r = ((-aspectUV.x / 3.0) + (sqrt(3.0) / 3.0) * aspectUV.y) / size;

    vec2 hexCoord = hexRound(q, r);

    // Convert back to screen space for cell center
    float cellCenterX = (hexCoord.x * 1.5) * size;
    float cellCenterY = (hexCoord.x * sqrt(3.0) / 2.0 + hexCoord.y * sqrt(3.0)) * size;
    vec2 cellCenter = vec2(cellCenterX, cellCenterY);

    vec2 waveOrigin = vec2(u_centerX * u_aspectRatio, u_centerY);
    float dist = distance(cellCenter, waveOrigin);

    float maxDist = 0.0;
    maxDist = max(maxDist, distance(waveOrigin, vec2(0.0, 0.0)));
    maxDist = max(maxDist, distance(waveOrigin, vec2(u_aspectRatio, 0.0)));
    maxDist = max(maxDist, distance(waveOrigin, vec2(0.0, 1.0)));
    maxDist = max(maxDist, distance(waveOrigin, vec2(u_aspectRatio, 1.0)));

    float radius = u_progress * (maxDist + 2.0 * mappedSmoothness) - mappedSmoothness;
    float factor = smoothstep(radius - mappedSmoothness, radius + mappedSmoothness, dist);
    color = mix(color2, color1, factor);
}

void vortex() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);
    float feather = max(0.015, mappedSmoothness * 1.5);
    vec2 center = vec2(u_centerX * u_aspectRatio, u_centerY);
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);
    vec2 delta = aspectUV - center;
    float dist = length(delta);
    float angle = atan(delta.y, delta.x) + (1.0 - u_progress) * 3.14159265;
    float normAngle = (angle + 3.14159265) / 6.2831853;
    float arms = 3.0;
    float spiral = dist + fract(normAngle * arms) * 0.25;

    float maxDist = length(max(center, vec2(u_aspectRatio, 1.0) - center));
    float edge = u_progress * (maxDist + 0.25 + 2.0 * feather) - feather;
    float factor = smoothstep(edge - feather, edge + feather, spiral);
    color = mix(color2, color1, factor);
}

void pixel() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);
    float feather = max(0.02, mappedSmoothness * 1.5);
    vec2 center = vec2(u_centerX * u_aspectRatio, u_centerY);
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);

    float size = max(u_cellSize * 0.75, 0.02);
    vec2 cell = floor(aspectUV / size);
    float noise = fract(sin(dot(cell, vec2(12.9898, 78.233))) * 43758.5453);

    float maxDist = length(max(center, vec2(u_aspectRatio, 1.0) - center));
    float distNorm = distance(aspectUV, center) / max(maxDist, 0.001);
    float threshold = mix(distNorm, noise, 0.35);

    float edge = u_progress * (1.0 + 2.0 * feather) - feather;
    float factor = smoothstep(edge - feather, edge + feather, threshold);
    color = mix(color2, color1, factor);
}

void diamond() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);
    float feather = max(0.05, mappedSmoothness * 2.5);
    vec2 center = vec2(u_centerX * u_aspectRatio, u_centerY);
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);

    float size = max(u_cellSize * 1.15, 0.0345);
    vec2 cellIndex = floor(aspectUV / size);
    vec2 cellCenter = (cellIndex + 0.5) * size;
    vec2 inCell = abs(aspectUV - cellCenter) / (size * 0.5);
    float diamondMetric = inCell.x + inCell.y;

    float maxDist = length(max(center, vec2(u_aspectRatio, 1.0) - center));
    float delay = (distance(cellCenter, center) / max(maxDist, 0.001)) * 0.4;
    float localProgress = clamp((u_progress - delay) / max(1.0 - delay, 0.0001), 0.0, 1.0);
    float radius = localProgress * (2.0 + 2.0 * feather) - feather;
    float factor = smoothstep(radius - feather, radius + feather, diamondMetric);
    color = mix(color2, color1, factor);
}

void golden() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);
    float feather = max(0.02, mappedSmoothness * 1.6);
    vec2 center = vec2(u_centerX * u_aspectRatio, u_centerY);
    vec2 aspectUV = vec2(uv.x * u_aspectRatio, uv.y);
    vec2 delta = aspectUV - center;
    float dist = length(delta);
    float angle = atan(delta.y, delta.x);

    float maxDist = length(max(center, vec2(u_aspectRatio, 1.0) - center));

    // Golden ratio logarithmic spiral (growth rate b = ln(1.6180339887) / (pi / 2) ≈ 0.306349)
    float b = 0.306349;
    float phase = radians(u_angle) + u_progress * 6.2831853;
    float deltaTheta = mod(angle - phase, 6.2831853);
    float goldenDist = (dist / max(maxDist, 0.001)) * exp(-b * deltaTheta);

    float edge = u_progress * (1.0 + 2.0 * feather) - feather;
    float factor = smoothstep(edge - feather, edge + feather, goldenDist);
    color = mix(color2, color1, factor);
}

void melt() {
    vec2 uv = qt_TexCoord0;
    vec4 color1 = sampleSource(u_source1, uv, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float mappedSmoothness = mix(0.001, 0.5, u_smoothness * u_smoothness);
    float feather = max(0.02, mappedSmoothness * 1.5);

    // Multi-harmonic organic liquid melt wave
    float wave = sin(uv.x * 14.0 + radians(u_angle)) * 0.05
               + sin(uv.x * 32.0 - radians(u_angle) * 1.5) * 0.025
               + cos(uv.x * 7.0 + 1.2) * 0.04;

    float drip = uv.y + wave;
    float waveAmplitude = 0.115;
    float sweepSpan = 1.0 + 2.0 * waveAmplitude;
    float edge = u_progress * (sweepSpan + 2.0 * feather) - waveAmplitude - feather;
    float factor = smoothstep(edge - feather, edge + feather, drip);
    color = mix(color2, color1, factor);
}

// Old-TV power-off: the current wallpaper squashes into a glowing horizontal line over
// the new wallpaper, the line pinches into a dot, and the dot fades out. Returns
// premultiplied color.
vec4 crtColor(vec2 uv, float progress, float edge) {
    float squash = smoothstep(0.0, 0.55, progress);
    float pinch = smoothstep(0.5, 0.85, progress);
    float whiten = smoothstep(0.2, 0.55, progress);
    float dotFade = 1.0 - smoothstep(0.85, 1.0, progress);
    float thickness = 0.004;

    float scaleY = mix(1.0, thickness, squash);
    float scaleX = max(mix(1.0, 0.0, pinch), thickness / max(u_aspectRatio, 0.0001));

    // Box in aspect-corrected space: square corners while squashing, rounding in only
    // during the pinch so the final dot is circular.
    vec2 p = vec2((uv.x - 0.5) * u_aspectRatio, uv.y - 0.5);
    vec2 halfSize = vec2(scaleX * u_aspectRatio, scaleY) * 0.5;
    float corner = min(halfSize.x, halfSize.y) * pinch;
    vec2 q = abs(p) - halfSize + corner;
    float dist = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - corner;
    float mask = 1.0 - smoothstep(-edge, edge, dist);

    vec2 sampleUV = clamp((uv - 0.5) / vec2(scaleX, scaleY) + 0.5, 0.0, 1.0);
    vec4 texel = sampleSource(u_source1, sampleUV, u_imageWidth1, u_imageHeight1, u_sourceKind1, u_sourceColor1);
    vec3 color = mix(texel.rgb, vec3(1.0), whiten);
    float content = mask * dotFade;
    float glow = exp(-max(dist, 0.0) * 90.0) * whiten * dotFade * 0.6;

    float alpha = clamp(content + glow, 0.0, 1.0);
    vec3 rgb = min(color * content + vec3(glow), vec3(alpha));
    return vec4(rgb, alpha);
}

void crt() {
    vec2 uv = qt_TexCoord0;
    vec4 color2 = sampleSource(u_source2, uv, u_imageWidth2, u_imageHeight2, u_sourceKind2, u_sourceColor2);

    float edge = mix(0.0015, 0.02, u_smoothness * u_smoothness);
    vec4 crt = crtColor(uv, u_progress, edge);
    color = vec4(crt.rgb + color2.rgb * (1.0 - crt.a), 1.0);
}

void main() {
    if (effect < 0.5) fade();
    else if (effect < 1.5) wipe();
    else if (effect < 2.5) disc();
    else if (effect < 3.5) stripes();
    else if (effect < 4.5) zoom();
    else if (effect < 5.5) honeycomb();
    else if (effect < 6.5) vortex();
    else if (effect < 7.5) pixel();
    else if (effect < 8.5) diamond();
    else if (effect < 9.5) golden();
    else if (effect < 10.5) melt();
    else if (effect < 11.5) crt();
    fragColor = color * qt_Opacity;
}

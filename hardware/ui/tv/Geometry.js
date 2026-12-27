.pragma library

// Edges are margins in output-local logical pixels, ordered left, top, right, bottom.
function start(screen) {
    const w = screen.logical.width, h = screen.logical.height
    return [Math.round(w*.11), Math.round(h*.12), Math.round(w*.10), Math.round(h*.13)]
}
function margins(screen, box) {
    return [box.x, box.y, screen.logical.width-box.x-box.width, screen.logical.height-box.y-box.height]
}
function change(screen, values, edge, next) {
    const copy = values.slice()
    const size = edge % 2 ? screen.logical.height : screen.logical.width
    // Both axes must keep at least half of the displayed logical extent.
    copy[edge] = Math.round(Math.min(Math.floor(size/2)-copy[(edge+2)%4], Math.max(0, next)))
    return copy
}
function rectangle(screen, values) {
    return {x:values[0], y:values[1], width:screen.logical.width-values[0]-values[2],
            height:screen.logical.height-values[1]-values[3]}
}

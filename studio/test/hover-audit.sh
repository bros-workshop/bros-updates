# Sourced by nested-layout.sh --hover. One temporary config per independent shard.
# testguard: not-an-entry-point (sourced helper)
hover_audit() {
    local shards=${STUDIO_SHARDS:-4} pids=() taskdir log
    for (( shard=0; shard<shards; shard++ )); do
        taskdir="$out/probe-$shard"
        cp -rL "$TR/studio/ui" "$taskdir"
        cp "$here/HoverAudit.qml" "$taskdir/"
        if [[ ${STUDIO_AUDIT_SMALL:-0} == 1 ]]; then
            sed -i 's/width: Math.min(1280, Screen.width)/width: 900/; s/height: Math.min(760, Screen.height - 32)/height: 600/' "$taskdir/shell.qml"
        fi
        sed -i '/^    id: app$/a\    property bool searchingForAudit: false\n    function beginAuditSearch() { searchingForAudit = true; search.text = "a"; queueProviders() }\n    function endAuditSearch() { search.text = "" }\n    HoverAudit { parent: win.contentItem; app: app; grid: choicesGrid; scroll: stageScroll; frame: frame }' "$taskdir/shell.qml"
        sed -i '/^    id: frame$/a\    readonly property bool posterReady: stripReady || (first.status === Image.Ready && first.visible && first.source.toString() === still) || (second.status === Image.Ready && second.visible && second.source.toString() === still)' "$taskdir/PreviewFrame.qml"
        log="$out/hover-$shard.log"
        "${WENV[@]}" STUDIO_AUDIT_KEYS="${STUDIO_AUDIT_KEYS:-}" STUDIO_LATENCY="${STUDIO_LATENCY:-0}" STUDIO_AUDIT_PAGE="${STUDIO_AUDIT_PAGE:-}" STUDIO_PAGE=bouncer STUDIO_SHARD="$shard" STUDIO_SHARDS="$shards" nice -n 10 timeout 3600 qs -p "$taskdir" >"$log" 2>&1 &
        pids+=("$!")
    done
    local result=0
    for pid in "${pids[@]}"; do wait "$pid" || result=1; done
    for (( shard=0; shard<shards; shard++ )); do
        rg 'HOVER_DONE' "$out/hover-$shard.log" || result=1
    done
    return "$result"
}

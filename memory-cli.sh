#!/bin/bash
# memory-cli.sh - Unified Memory CLI v2.0
# Usage: memory-cli.sh <command> [args...]

WORKSPACE="${VERA_MEMORY_WORKSPACE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
PYTHON="python3"
SCRIPT="$WORKSPACE/enhanced_memory.py"

case "${1:-help}" in
    search|s)
        shift
        $PYTHON "$SCRIPT" search "$@"
        ;;
    log|l)
        shift
        $PYTHON "$SCRIPT" log "$@"
        ;;
    health|h)
        $PYTHON "$SCRIPT" health
        ;;
    status|st)
        $PYTHON "$SCRIPT" status
        ;;
    rebuild|r)
        $PYTHON "$SCRIPT" rebuild
        ;;
    telemetry|t)
        $PYTHON "$SCRIPT" telemetry
        ;;
    doctor|doc)
        $PYTHON "$SCRIPT" doctor
        ;;
    golden-test|golden|gt)
        $PYTHON "$SCRIPT" golden-test
        ;;
    backup|b)
        $PYTHON "$SCRIPT" backup
        ;;
    remember|rem)
        shift
        $PYTHON "$SCRIPT" remember "$@"
        ;;
    forget|fg)
        shift
        $PYTHON "$SCRIPT" forget "$@"
        ;;
    distill|ds)
        shift
        $PYTHON "$SCRIPT" distill "$@"
        ;;
    unified|u)
        shift
        $PYTHON - "$@" <<'PY'
from enhanced_memory import memory_unified_search
import sys

query = " ".join(sys.argv[1:]).strip()
if not query:
    print("❌ Provide search query")
    raise SystemExit(1)

results = memory_unified_search(query)
if not results:
    print('No results found.')
else:
    summary = results[0].get('_summary', {})
    print(f"Overall: {summary.get('overall_tag', '?')} ({summary.get('result_count', 0)} results, best: {summary.get('best_score', 0):.3f})")
    print()
    for i, r in enumerate(results, 1):
        print(f"{i}. [{r['confidence']}] ({r['source']}) score={r['score']:.3f}")
        print(f"   {r['content'][:200]}")
        print()
PY
        ;;
    cleanup|c)
        if [[ -x "$WORKSPACE/memory-cleanup.sh" ]]; then
            bash "$WORKSPACE/memory-cleanup.sh" "$@"
        else
            echo "cleanup extension not installed" >&2; exit 2
        fi
        ;;
    warn|w|surface|sf|dashboard|d|maintenance|m|incident|i)
        if [[ -f "$WORKSPACE/proactive_memory.py" ]]; then
            cmd="$1"; shift
            $PYTHON "$WORKSPACE/proactive_memory.py" "$cmd" "$@"
        else
            echo "proactive_memory extension not installed in this public build" >&2; exit 2
        fi
        ;;
    help|*)
        echo "🧠 Memory CLI v3.0 (Proactive)"
        echo ""
        echo "Core:"
        echo "  search <query>    Vector memory search"
        echo "  log <desc> [...]  Log experience (desc, details, commands, lessons, tags)"
        echo "  unified <query>   Multi-source search (vector + telegram + daily)"
        echo ""
        echo "Extensions:"
        echo "  warn/surface/dashboard/maintenance/incident require optional proactive_memory.py"
        echo ""
        echo "System:"
        echo "  health            Quick health check"
        echo "  status            Full system status"
        echo "  rebuild           Force index rebuild"
        echo "  telemetry         Search telemetry"
        echo "  doctor            Deep diagnostics"
        echo "  golden-test       Run golden query suite"
        echo "  backup            Backup memory DB/index/scripts"
        echo "  remember <text>   Store durable fact/lesson/rule"
        echo "  forget <p> <why>  Soft-deprecate memory pattern"
        echo "  distill [date]    Create distilled daily memory"
        echo "  cleanup [args]    Run memory maintenance/cleanup"
        echo ""
        echo "Shortcuts: s=search, l=log, h=health, st=status, r=rebuild, u=unified"
        echo "           t=telemetry, doc=doctor, gt=golden-test, b=backup"
        echo "           rem=remember, fg=forget, ds=distill"
        echo "           w=warn, sf=surface, d=dashboard, m=maintenance, i=incident"
        ;;
esac

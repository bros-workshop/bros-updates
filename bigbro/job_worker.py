"""One process per grant. Only these local owners can accept approved work."""
from pathlib import Path
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / p) for p in ("bigbro", "core/lib", "lingo/lib")]
    import backup_job
    import job_notice
    import job_runner

    job_runner.serve({"backup": (backup_job.execute, job_notice.notify)})


if __name__ == "__main__":
    main()

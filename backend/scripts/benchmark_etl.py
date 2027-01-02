"""Measure standalone stages and independent tracked HTTP runs on fresh sources."""

from argparse import ArgumentParser
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from app.pipelines.extraction import get_extractor
from app.pipelines.processing import process_batch
from scripts.demo_etl_api import invoice_count, isolated_api, register, upload, verify
from scripts.synthetic_invoices import SEED, expected_counts, synthetic_csv


def benchmark(sizes: list[int], repeats: int, seed: int):
    if not 1 <= repeats <= 10:
        raise ValueError("Use 1 to 10 repeats")
    with isolated_api() as (client, sessions), TemporaryDirectory() as directory:
        path = Path(directory) / "synthetic.csv"
        print("rows inserted duplicate rejected extract_ms process_ms http_ms rows_per_sec")
        for index, size in enumerate(sizes):
            data = synthetic_csv(size, seed)
            expected = expected_counts(size)
            path.write_bytes(data)
            timings = []
            for n in range(repeats):
                stage_key = register(client, f"Components {index}-{n}")
                batch = get_extractor("CSV").extract(path)
                processed = process_batch(UUID(stage_key), batch, sessions)
                verify(processed.model_dump(exclude={"outcomes"}), expected)

                key = register(client, f"HTTP {index}-{n}")
                start = perf_counter()
                run = upload(client, key, data)
                elapsed = (perf_counter() - start) * 1000
                verify(run, expected)
                if any(invoice_count(sessions, k) != expected[0] for k in (key, stage_key)):
                    raise RuntimeError("Stored invoice count mismatch")
                timings.append((batch.duration_ms, processed.duration_ms, elapsed))
            extract, process, total = [median(column) for column in zip(*timings, strict=True)]
            print(
                size,
                *expected,
                f"{extract:.2f} {process:.2f} {total:.2f} {1000 * size / total:.1f}",
            )


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 1000, 5000])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    benchmark(args.sizes, args.repeats, args.seed)

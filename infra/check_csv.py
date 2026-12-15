"""Prevalidación de tamaño para fixtures locales, sin escribir en la base."""
import csv
from pathlib import Path
import sys

MAX_BYTES = 5_000_000
MAX_ROWS = 5_000


def check(path):
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Se requiere un archivo de 1 a 5 000 000 bytes")
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        next(reader, None)
        count = 0
        for row in reader:
            if not any(field.strip() for field in row):
                continue
            count += 1
            if count > MAX_ROWS:
                raise ValueError("Máximo de 5 000 filas sin contar la cabecera")
        if not count:
            raise ValueError("Faltan filas de datos")
        return count


if __name__ == "__main__":
    try:
        print(f"{check(Path(sys.argv[1]))} filas dentro de los límites de ensayo")
    except (ValueError, OSError, csv.Error) as error:
        raise SystemExit(str(error))

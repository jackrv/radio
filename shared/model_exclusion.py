"""Один важкий лабораторний процес (MLX) за раз."""
import os
from contextlib import contextmanager

from shared.instance_lock import acquire_instance_lock
from shared.paths import place, root_of


@contextmanager
def lab_model_slot(db_path):
    lab = acquire_instance_lock(place(root_of(db_path), ".asr-lab.lock"))
    if lab is None:
        raise RuntimeError('Інший лабораторний прогін уже використовує модель')
    try:
        yield
    finally:
        os.close(lab)

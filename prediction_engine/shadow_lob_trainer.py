"""Stage 3 (Shadow DL Module): Modular PyTorch DeepLOB (5-level) & TLOB Trainer.

Trains offline on daily Parquet LOB logs (data/lob_logs/YYYY-MM-DD/<symbol>.parquet)
without blocking Stage 1/2 real-time inference.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset

from prediction_engine.config import ScalpingConfig
from prediction_engine.features import FEATURE_NAMES_V1, RobustZScoreNorm
from prediction_engine.labeling import compute_triple_barrier_labels

# 5 levels * (bid_p, bid_q, ask_p, ask_q) = 20 LOB features
LOB_5_COLUMNS: tuple[str, ...] = tuple(
    col
    for lvl in range(1, 6)
    for col in (f"bid_p_{lvl}", f"bid_q_{lvl}", f"ask_p_{lvl}", f"ask_q_{lvl}")
)

ORDER_COUNT_5_COLUMNS: tuple[str, ...] = tuple(
    col
    for lvl in range(1, 6)
    for col in (f"bid_o_{lvl}", f"ask_o_{lvl}")
)

HYBRID_ALL_FEATURE_COLUMNS: tuple[str, ...] = (
    *LOB_5_COLUMNS,
    *ORDER_COUNT_5_COLUMNS,
    *FEATURE_NAMES_V1,
)


class DeepLOB5Level(nn.Module):
    """5-level DeepLOB (Conv2d spatial/temporal + Inception + LSTM) for 20 LOB features."""

    def __init__(self, num_classes: int = 3, hidden_dim: int = 64) -> None:
        super().__init__()
        # Input shape: (B, 1, T, 20)
        self.conv1 = nn.Sequential(
            nn.Conv2d(1, 16, kernel_size=(1, 2), stride=(1, 2)),
            nn.LeakyReLU(0.01),
            nn.Conv2d(16, 16, kernel_size=(4, 1), padding=(1, 0)),
            nn.LeakyReLU(0.01),
            nn.Conv2d(16, 16, kernel_size=(1, 2), stride=(1, 2)),
            nn.LeakyReLU(0.01),
            nn.Conv2d(16, 32, kernel_size=(1, 5)),
            nn.LeakyReLU(0.01),
        )
        # Inception block over temporal dimension (B, 32, T', 1)
        self.inc1 = nn.Conv2d(32, 32, kernel_size=(1, 1))
        self.inc2 = nn.Sequential(
            nn.Conv2d(32, 32, kernel_size=(1, 1)),
            nn.LeakyReLU(0.01),
            nn.Conv2d(32, 32, kernel_size=(3, 1), padding=(1, 0)),
        )
        self.inc3 = nn.Sequential(
            nn.MaxPool2d(kernel_size=(3, 1), stride=(1, 1), padding=(1, 0)),
            nn.Conv2d(32, 32, kernel_size=(1, 1)),
        )
        self.act = nn.LeakyReLU(0.01)
        self.lstm = nn.LSTM(input_size=96, hidden_size=hidden_dim, num_layers=1, batch_first=True)
        self.head = nn.Linear(hidden_dim, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, T, 20) -> (B, 1, T, 20)
        if x.dim() == 3:
            x = x.unsqueeze(1)
        h = self.conv1(x)
        h_inc = torch.cat([self.inc1(h), self.inc2(h), self.inc3(h)], dim=1)
        h_inc = self.act(h_inc).squeeze(-1).permute(0, 2, 1)  # (B, T', 96)
        out, _ = self.lstm(h_inc)
        return self.head(out[:, -1, :])


class TLOBModel(nn.Module):
    """Transformer-based Limit Order Book (TLOB) encoder for 5-level LOB sequences."""

    def __init__(
        self,
        in_features: int = 20,
        d_model: int = 64,
        nhead: int = 4,
        num_layers: int = 2,
        num_classes: int = 3,
        max_len: int = 128,
    ) -> None:
        super().__init__()
        self.proj = nn.Linear(in_features, d_model)
        self.pos_emb = nn.Parameter(torch.zeros(1, max_len, d_model))
        enc_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=nhead,
            dim_feedforward=d_model * 2,
            dropout=0.1,
            batch_first=True,
        )
        self.encoder = nn.TransformerEncoder(enc_layer, num_layers=num_layers)
        self.norm = nn.LayerNorm(d_model)
        self.head = nn.Linear(d_model, num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, T, F)
        seq_len = x.size(1)
        h = self.proj(x) + self.pos_emb[:, :seq_len, :]
        h = self.encoder(h)
        h = self.norm(h[:, -1, :])
        return self.head(h)


@dataclass(frozen=True, slots=True)
class ShadowTrainReport:
    architecture: str
    epochs: int
    samples: int
    final_loss: float
    val_accuracy: float
    checkpoint_path: str | None


def load_parquet_lob_dataframe(lob_paths: Sequence[Path | str]) -> pd.DataFrame:
    """Load and chronologically sort Parquet LOB logs."""
    frames: list[pd.DataFrame] = []
    for p in lob_paths:
        path = Path(p)
        if path.is_dir():
            for file_p in sorted(path.rglob("*.parquet")):
                frames.append(pq.read_table(file_p).to_pandas())
        elif path.is_file():
            frames.append(pq.read_table(path).to_pandas())
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    if "timestamp_ms" in df.columns:
        df = df.sort_values("timestamp_ms").reset_index(drop=True)
    return df


def build_lob_sequences(
    df: pd.DataFrame,
    *,
    seq_len: int = 20,
    config: ScalpingConfig | None = None,
    all_features: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """Build causal (N, seq_len, F) sequences and Triple-Barrier class targets {0,1,2}.

    When ``all_features=True``, uses hybrid tensor ``[LOB_5_COLUMNS (20) + order_counts (10) + FEATURE_NAMES_V1 (23)]``.
    """
    feature_cols = HYBRID_ALL_FEATURE_COLUMNS if all_features else LOB_5_COLUMNS
    for col in feature_cols:
        if col not in df.columns:
            df[col] = 0.0

    tb = compute_triple_barrier_labels(df, config=config)
    # Map {-1, 0, 1} -> {0, 1, 2}
    y_all = (tb.labels + 1).astype(np.int64)
    raw_X = df[list(feature_cols)].to_numpy(dtype=np.float64)

    n = len(df)
    split_idx = max(seq_len + 10, int(n * 0.8))
    norm = RobustZScoreNorm(clip=3.0).fit(raw_X[:split_idx])
    X_norm = norm.transform(raw_X)

    seqs: list[np.ndarray] = []
    targets: list[int] = []
    for end_idx in range(seq_len, n):
        seqs.append(X_norm[end_idx - seq_len : end_idx])
        targets.append(int(y_all[end_idx - 1]))

    n_feat = len(feature_cols)
    if not seqs:
        return np.empty((0, seq_len, n_feat), dtype=np.float32), np.empty((0,), dtype=np.int64)
    return np.asarray(seqs, dtype=np.float32), np.asarray(targets, dtype=np.int64)


def train_shadow_lob_model(
    df: pd.DataFrame,
    *,
    architecture: str = "deeplob",
    seq_len: int = 20,
    epochs: int = 5,
    batch_size: int = 32,
    lr: float = 1e-3,
    checkpoint_path: Path | str | None = None,
    config: ScalpingConfig | None = None,
    all_features: bool = False,
) -> ShadowTrainReport:
    """Offline trainer for Shadow DeepLOB5Level or TLOBModel."""
    X, y = build_lob_sequences(df, seq_len=seq_len, config=config, all_features=all_features)
    if len(X) < 10:
        raise ValueError(f"Insufficient LOB sequence samples ({len(X)}) for Shadow DL training")

    split = max(4, int(len(X) * 0.8))
    X_tr, y_tr = torch.from_numpy(X[:split]), torch.from_numpy(y[:split])
    X_va, y_va = torch.from_numpy(X[split:]), torch.from_numpy(y[split:])

    arch = architecture.strip().lower()
    in_features = int(X.shape[2])
    if arch == "deeplob":
        model: nn.Module = DeepLOB5Level(num_classes=3)
    elif arch == "tlob":
        model = TLOBModel(in_features=in_features, num_classes=3, max_len=max(128, seq_len))
    else:
        raise ValueError(f"Unknown shadow LOB architecture: {architecture}")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = model.to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    loss_fn = nn.CrossEntropyLoss()

    loader = DataLoader(TensorDataset(X_tr, y_tr), batch_size=batch_size, shuffle=False)
    final_loss = 0.0
    model.train()
    for _ in range(max(1, epochs)):
        epoch_loss = 0.0
        steps = 0
        for bx, by in loader:
            bx, by = bx.to(device), by.to(device)
            opt.zero_grad()
            logits = model(bx)
            loss = loss_fn(logits, by)
            loss.backward()
            opt.step()
            epoch_loss += float(loss.item())
            steps += 1
        final_loss = epoch_loss / max(1, steps)

    model.eval()
    val_acc = 0.0
    if len(X_va) > 0:
        with torch.no_grad():
            preds = model(X_va.to(device)).argmax(dim=-1).cpu()
            val_acc = float((preds == y_va).float().mean().item())

    saved_path: str | None = None
    if checkpoint_path is not None:
        cp = Path(checkpoint_path)
        cp.parent.mkdir(parents=True, exist_ok=True)
        torch.save({"arch": arch, "state_dict": model.state_dict(), "seq_len": seq_len}, cp)
        saved_path = str(cp)

    return ShadowTrainReport(
        architecture=arch,
        epochs=epochs,
        samples=len(X),
        final_loss=final_loss,
        val_accuracy=val_acc,
        checkpoint_path=saved_path,
    )

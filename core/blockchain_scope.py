"""Project scope: RIF only takes funding calls that are about blockchain / DLT.

Decision (2026-11-22): the project must be blockchain-related only. The ESG,
DID, DePIN and Stablecoins term lists also match calls with no blockchain angle
(climate science, EU identity wallets, IoT sensors, payment rails); the live run
of 2026-11-22 accepted 8 EU climate calls, none of which mentions blockchain.

The check reads only the call's own source text (the "## Raw Content" section of
its funding artifact, or the record's source fields), never RIF metadata: every
funding artifact carries RIF's domain list and a "#Blockchain" tag.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from core.schemas import _keyword_occurrences

BLOCKCHAIN_TERMS: tuple[str, ...] = (
    "blockchain", "blockchains", "distributed ledger", "distributed ledgers", "dlt",
    "smart contract", "smart contracts", "on-chain", "onchain", "off-chain", "offchain", "web3",
    "crypto-asset", "crypto-assets", "crypto asset", "crypto assets",
    "cryptocurrency", "cryptocurrencies", "digital asset", "digital assets",
    "tokenization", "tokenisation", "tokenized", "tokenised",
    "stablecoin", "stablecoins", "defi", "decentralized finance", "decentralised finance",
    "nft", "nfts", "dao", "daos",
    "ethereum", "bitcoin", "solana", "polkadot", "filecoin", "cardano",
    "layer 2", "layer-2", "rollup", "rollups",
    "zero-knowledge", "zero knowledge", "zk-snark", "zk-snarks", "zk-stark", "zk-starks", "zkp",
    "cross-chain",
    "mev", "decentralized identifier", "decentralised identifier", "self-sovereign identity",
    "depin", "decentralized physical infrastructure",
    "e-money token", "asset-referenced token",
    # Blockchain consensus mechanisms named without the word "blockchain"
    # (live 2026-11-22: an FBA paper cited by a Stellar proposal).
    "federated byzantine agreement", "stellar consensus protocol",
    # The Stellar protocol repository and developer material name the network and
    # protocol without saying "blockchain" (live 2026-11-23: stellar/stellar-protocol
    # README: "changes to the core protocol of the Stellar network").
    "stellar network", "stellar protocol", "soroban",
    # stellar-core issue/PR text names the implementation, not the network.
    "stellar-core", "stellar core",
    # stellar-core's README: "maintains a local copy of a cryptographic ledger".
    "cryptographic ledger",
)

_RAW_CONTENT = re.compile(r"##\s*Raw Content\s*\n(.*?)(?:\n\s*##\s*Tags\b|\Z)", re.S)
_SOURCE_FIELDS = ("title", "program_name", "problem", "description", "eligibility", "deliverables")


def call_source_text(record: dict[str, Any]) -> str:
    """The call's own text: its artifact's raw content, else its source fields."""
    path = str(record.get("markdown_path") or "")
    if path:
        try:
            match = _RAW_CONTENT.search(Path(path).read_text(encoding="utf-8"))
        except OSError:
            match = None
        if match and match.group(1).strip():
            return match.group(1)
    return "\n".join(str(record.get(field) or "") for field in _SOURCE_FIELDS)


def blockchain_terms_in(text: str) -> list[str]:
    return [term for term in BLOCKCHAIN_TERMS if _keyword_occurrences(text, term)]


def blockchain_scope_enforced() -> bool:
    """Blockchain-only scope is on unless RIF_PROJECT_SCOPE is set to "all"."""
    return os.environ.get("RIF_PROJECT_SCOPE", "blockchain").strip().casefold() != "all"


def is_about_blockchain(title: str, texts: list[str]) -> bool:
    """Blockchain is a subject of the evidence, not a passing mention.

    True when the title names a blockchain technology, or at least two distinct
    sentences of the evidence do. One passing mention ("technologies such as
    federated learning and blockchain have been applied in ophthalmology") is not
    enough (live false positive, 2026-11-22).
    """
    import re as _re

    if blockchain_terms_in(str(title or "")):
        return True
    sentences = {
        _re.sub(r"\s+", " ", s).strip().casefold()
        for text in texts for s in _re.split(r"(?<=[.!?])\s+", str(text or "")) if s.strip()
    }
    return sum(1 for s in sentences if blockchain_terms_in(s)) >= 2

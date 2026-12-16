"""Registro de los ficheros externos que entran en el ciclo R.

Cada entrada dice a qué conjunto pertenece (dataset id), dónde está el
fichero (ruta relativa a la raíz de datos), en qué idioma está, de dónde
salió (nota de revisión u origen) y su SHA-256 medido el 2026-12-04.

La raíz de datos solo se lee: este módulo nunca escribe en ella. Por
defecto es la variable de entorno ``RAGMUR_EXTERNAL_BENCHMARKS`` o, si no
existe, ``~/.local/share/ragmur/external-benchmarks``.

La orden ``python -m eval.external.registry --print`` vuelca el registro
como JSON (sirve para regenerar esta tabla tras una descarga nueva).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

CHUNK_SIZE = 1 << 20  # Trozos de 1 MiB al calcular el hash.
# Conjuntos del ciclo Q: `ensure()` sin `names` no los exige (cada cargador los
# comprueba con `ensure_file`), así preparar una etapa R no los necesita.
Q_DATASETS: frozenset[str] = frozenset(
    {"mface", "esxnli", "eswiki-corpus", "ragquas", "messirve-es"}
)


class RegistryError(Exception):
    """Un fichero del registro falta o su hash no coincide."""


@dataclass(frozen=True)
class ExternalFile:
    """Un fichero que entra en el ciclo."""

    dataset_id: str
    relative_path: str
    language: str
    sha256: str
    source: str


REGISTRY: tuple[ExternalFile, ...] = (
    # MIRACL-es, solo dev (bge-m3 y el reranker vieron el train).
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_qrels/miracl-v1.0-es/topics/topics.miracl-v1.0-es-dev.tsv",
        language="es",
        sha256="5e93b5a1cea22a44912e6ad242147c58719dd8ce4bb6304264a53876b70e65ac",
        source="HF miracl/miracl (miracl-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_qrels/miracl-v1.0-es/qrels/qrels.miracl-v1.0-es-dev.tsv",
        language="es",
        sha256="2d9441de1e25d7d2faf54f757db618ad5a2927337862a367f1a60e87ef7e40b2",
        source="HF miracl/miracl (miracl-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-0.jsonl.gz",
        language="es",
        sha256="e261da2adb2a5d817756dc6d9f977ab70d5ee350faad7b6e129531413d8fae89",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-1.jsonl.gz",
        language="es",
        sha256="5b401eb58a17f0e79ae65bff467002198e0941f06e1e4be3281c2170be18e044",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-2.jsonl.gz",
        language="es",
        sha256="ec29aa9739b53773794263af43bd91a796c698c9e5afe1b42a44582eccee554c",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-3.jsonl.gz",
        language="es",
        sha256="4e10f379d2f915d141e24ea795941dc009925b3017260bb857e075559838277e",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-4.jsonl.gz",
        language="es",
        sha256="f294274f3f006e0701df91e97d2faeca5d7fce2d89ff55ccdc128ce733a03a3d",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-5.jsonl.gz",
        language="es",
        sha256="92c7c42da0695eee50da92bfd6b901ab617c6bc9d73b49501dd1d141d7f71af5",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-6.jsonl.gz",
        language="es",
        sha256="93bee2777c2a60dcf0c1d55e840b0b2a8bd910c2eacabe7241b78b6f30f05bcf",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-7.jsonl.gz",
        language="es",
        sha256="f2468bc7e7e5e8cbb255e7e6209c8b6b3811cb05dc90f6d8563a78697f544914",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-8.jsonl.gz",
        language="es",
        sha256="efb2be897deedad614cde103981c78a60609a7948e6810e439e8c753e4b57878",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-9.jsonl.gz",
        language="es",
        sha256="aeaf18be6c02823abda01da4f149b49b1860112e09572023203fed923fae0155",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-10.jsonl.gz",
        language="es",
        sha256="786c4719e7ca55c39f35bebf08187e029ff3c60cc03a3a48206c7ac82ae4cc87",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-11.jsonl.gz",
        language="es",
        sha256="9dd5999ea0758dffddae62cf520acf49df4c740b11d84edae89fde1aee61bab4",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-12.jsonl.gz",
        language="es",
        sha256="0a96b56afc525ae6d09723e261520dabdeb798e7108ac2fc6da7d86332a97e4e",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-13.jsonl.gz",
        language="es",
        sha256="4971d40595f1ac490b7a5242ded410cbed6c8688b19a53fc972c5ae36e3c216e",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-14.jsonl.gz",
        language="es",
        sha256="9191f145e01d54f6a0a1a6a82a45c9bc32289b8b8b59c16b7fd6ed9e3bb4cd80",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-15.jsonl.gz",
        language="es",
        sha256="35fb76b2007d723fef8a035478585995cefc9c96cabe2102144ed6def185c357",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-16.jsonl.gz",
        language="es",
        sha256="85f4715e859a5712512e82747bda3a397b33ae96a13f960eedb60a482d1b1bd3",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-17.jsonl.gz",
        language="es",
        sha256="69da4bf00f0c306e83c023194c64eb0aaadbf0e0db982b6ea04fec023f37770f",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-18.jsonl.gz",
        language="es",
        sha256="021d4a9d1c3c12bf3ce6452e100225325eca4334886366672e62e560b0b5f2e9",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-19.jsonl.gz",
        language="es",
        sha256="87a7ba959c95322c1c52c01fe3c963f0f985a04a2af1a0c12b79b4c86fd8c380",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="miracl-es",
        relative_path="miracl_es_corpus/miracl-corpus-v1.0-es/docs-20.jsonl.gz",
        language="es",
        sha256="b83994557e57ce12211469223f1e63e47096a6e306bd6470a419d5c9eebf6448",
        source="HF miracl/miracl-corpus (miracl-corpus-v1.0-es), descargado 2026-12-03",
    ),
    # MLDR-es (bge-m3 y el reranker vieron el train: medir en dev/test).
    ExternalFile(
        dataset_id="mldr-es",
        relative_path="mldr_es/mldr-v1.0-es/corpus.jsonl.gz",
        language="es",
        sha256="5111a57ebc85829830055959dd3f49c49395c1d3b9cfb259bb7e619f393a949e",
        source="HF Shitao/MLDR (mldr-v1.0-es), descargado 2026-12-04",
    ),
    ExternalFile(
        dataset_id="mldr-es",
        relative_path="mldr_es/mldr-v1.0-es/dev.jsonl.gz",
        language="es",
        sha256="8f73271935a7745d178f0aa61d8528cc3a0dbf517e27b33345fe2d37bea97576",
        source="HF Shitao/MLDR (mldr-v1.0-es), descargado 2026-12-04",
    ),
    ExternalFile(
        dataset_id="mldr-es",
        relative_path="mldr_es/mldr-v1.0-es/test.jsonl.gz",
        language="es",
        sha256="0aca63692e5fa884c819e0d827d16508ebf9bd522edd7998cbb74e783c494bce",
        source="HF Shitao/MLDR (mldr-v1.0-es), descargado 2026-12-04",
    ),
    ExternalFile(
        dataset_id="mldr-es",
        relative_path="mldr_es/mldr-v1.0-es/train.jsonl.gz",
        language="es",
        sha256="573cd795e2a4286272562a69ab631c9d69cb6877486f83cc4e1ed6ed5ba310d8",
        source="HF Shitao/MLDR (mldr-v1.0-es), descargado 2026-12-04",
    ),
    ExternalFile(
        dataset_id="mldr-es",
        relative_path="mldr_es/qrels/qrels.mldr-v1.0-es-dev.tsv",
        language="es",
        sha256="feae1092f8dd148b923c3444443599a0a29f34f72682ae6b558e591aa6e39633",
        source="HF Shitao/MLDR (qrels), descargado 2026-12-04",
    ),
    ExternalFile(
        dataset_id="mldr-es",
        relative_path="mldr_es/qrels/qrels.mldr-v1.0-es-test.tsv",
        language="es",
        sha256="7041843b5034ed243e399ec2975b2b989b059030c01c244de8e4dcee8200a899",
        source="HF Shitao/MLDR (qrels), descargado 2026-12-04",
    ),
    # UniDoc-Bench: preguntas (parquet) y PDF originales (tar.gz por dominio).
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/commerce_manufacturing-00000-of-00001.parquet",
        language="en",
        sha256="ee3e7edcefd684af2ed0712ff6103ef45e364a24f8bb97ea02e69a3fcfce9cd3",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/construction-00000-of-00001.parquet",
        language="en",
        sha256="3bbd331894ca5e9a51bc3889cb00ef2a12a1ce8da3614bb76dd04636e2608a51",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/crm-00000-of-00001.parquet",
        language="en",
        sha256="092938590125c57ba10f55365ea23fe54864f58dd6a0eed46b8a558ce23ee018",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/education-00000-of-00001.parquet",
        language="en",
        sha256="b43282ad02b7887ab35fd189bb8d47c64caa1efb2dc71bc903d499e6e9417a16",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/energy-00000-of-00001.parquet",
        language="en",
        sha256="f0198739cbbd6f81ce44e7af83e01975cdbb3b13cd45712162da8d3904da4d86",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/finance-00000-of-00001.parquet",
        language="en",
        sha256="1c85eb3f45040b3d2e51a9abd5f655ce73e7801ede49cf317b81e962f621abb3",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/healthcare-00000-of-00001.parquet",
        language="en",
        sha256="835b1ada4b96d798a276a93b6560cd4f610dd058426f946e97c72ee6e5573f07",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/data/legal-00000-of-00001.parquet",
        language="en",
        sha256="fc2c10e58f0d8bd70e9fa077029fb92c3cdd4eb1bdb6b23b8c6c4b3c62b85d3e",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/commerce_manufacturing_pdfs.tar.gz",
        language="en",
        sha256="c5f99fcac4ac31e69acccc0928795a570622cd58cbdb54fd1dead754c9d49814",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/construction_pdfs.tar.gz",
        language="en",
        sha256="bbd803b13159cefe436d8d4382ddec1965c11187d724c82d21e24ef79317fa52",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/crm_pdfs.tar.gz",
        language="en",
        sha256="8d9a1e2d2b0d26c6ddbdbbb185fd115ef8d3d7602a4232bfb07bdbcaaa026d19",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/education_pdfs.tar.gz",
        language="en",
        sha256="bbf55a20d4f76e9e2f05e1acd8d758911e32f1654e06946e35fee91d08c12e6e",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/energy_pdfs.tar.gz",
        language="en",
        sha256="de84c95478521db64a07910555a4788da95bfb3da3c71479acd4a52123666ca3",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/finance_pdfs.tar.gz",
        language="en",
        sha256="3129b250d938977f1985925804e6df6660ae491cbe8618bb8bd21ed3f95235a6",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/healthcare_pdfs.tar.gz",
        language="en",
        sha256="32aea787382b77964d8e229727d70f3595310a12dd50c908d668f39f3534c202",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    ExternalFile(
        dataset_id="unidoc-bench",
        relative_path="unidoc_bench/legal_pdfs.tar.gz",
        language="en",
        sha256="216c2524f31127524b67049a2985d79260ae4fa8c82cceaea9cec3a377438841",
        source="HF Salesforce/UniDoc-Bench, descargado 2026-12-03/04",
    ),
    # AttributionBench: particiones de evaluación (dev, test, test fuera de dominio).
    ExternalFile(
        dataset_id="attributionbench",
        relative_path="attributionbench/merged_dev.jsonl",
        language="en",
        sha256="95b42b572c1a96f435683f23fb81eebe98e4c555b78866d0654f8cc405f8dbda",
        source="HF osunlp/AttributionBench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="attributionbench",
        relative_path="attributionbench/merged_test.jsonl",
        language="en",
        sha256="2b647fa0094ba55a989f21d2deb4119cf0b778a06cb21fd7ad95bfe96bd8cc52",
        source="HF osunlp/AttributionBench, descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="attributionbench",
        relative_path="attributionbench/test_ood.jsonl",
        language="en",
        sha256="e5fc544de2d2b1f04a1a8260bca173528e6c541cfe25200a0a9c8ccb92c6249f",
        source="HF osunlp/AttributionBench, descargado 2026-12-03",
    ),
    # LLM-AggreFact: particiones de evaluación (dev y test).
    ExternalFile(
        dataset_id="llm-aggrefact",
        relative_path="llm_aggrefact/data/dev-00000-of-00001.parquet",
        language="en",
        sha256="ca9a5bda9561bbc6f7327ef81ab41727fa10e96f96e9dc74ef32ba3af3c1d8a8",
        source="HF lytang/LLM-AggreFact, descargado 2026-12-04",
    ),
    ExternalFile(
        dataset_id="llm-aggrefact",
        relative_path="llm_aggrefact/data/test-00000-of-00001.parquet",
        language="en",
        sha256="ba6976c3da990a9d7b11670efaf4e3c93c1bd0530061ec742afd6b2d5bce698c",
        source="HF lytang/LLM-AggreFact, descargado 2026-12-04",
    ),
    # Open RAGBench (M04): preguntas y etiquetas. El corpus (1.000 JSON) se
    # comprueba con una sola huella en `search_ragbench.prepare_ragbench`.
    ExternalFile(
        dataset_id="open-ragbench",
        relative_path="open_ragbench/pdf/arxiv/queries.json",
        language="en",
        sha256="13822fc7efd6889eaf20a6809adfff1cf040699ec2254131a897850b922cac6f",
        source="HF vectara/open_ragbench (pdf/arxiv), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="open-ragbench",
        relative_path="open_ragbench/pdf/arxiv/qrels.json",
        language="en",
        sha256="c2ad02c5461402e643cb363e7ae562b7bba4a3f5a4e7a5149707365c82848580",
        source="HF vectara/open_ragbench (pdf/arxiv), descargado 2026-12-03",
    ),
    # Ciclo Q (Q00): exámenes nuevos del verificador en español. Sellados: solo
    # recuentos hasta Q06. mFACE, CC BY-NC-SA 4.0; esXNLI, sin licencia declarada
    # (solo evaluación privada). Ninguno entra en Git.
    ExternalFile(
        dataset_id="mface",
        relative_path="mface/mface_annotated_data.csv",
        language="multi",
        sha256="23d84ead1d1d651c858413ee9248e79e52d3b9b39e1ad975f0c18f7877b4d715",
        source=(
            "google-research/mface (Google Drive 1fsIK2pLMnzeIYlVH3j4APVBdxz-Zu6V0), "
            "descargado 2026-12-12"
        ),
    ),
    ExternalFile(
        dataset_id="esxnli",
        relative_path="esxnli/esxnli.tsv",
        language="es",
        sha256="e5a4ac15738511c8d021f66046234482bf57013b861ae536a86d08bef4ac3ffd",
        source="github.com/artetxem/esxnli (commit b03a5a4), descargado 2026-12-03",
    ),
    # Ciclo J: consultas de MessIRve-es (autocompletado de Google, CC BY-NC 4.0).
    ExternalFile(
        dataset_id="messirve-es",
        relative_path="messirve/es/train-00000-of-00001.parquet",
        language="es",
        sha256="b5df4bdb2fe302a9f43a6f6ade74832c079ac34e06a83b0e7d98eb061f5342b2",
        source="HF spanish-ir/messirve (config es), medido 2026-12-16",
    ),
    ExternalFile(
        dataset_id="messirve-es",
        relative_path="messirve/es/test-00000-of-00001.parquet",
        language="es",
        sha256="70669f3bbcd0d2c73943f482874b01681c37bf878fdd949d91dc40e40dba23c6",
        source="HF spanish-ir/messirve (config es), medido 2026-12-16",
    ),
    # Ciclo Q (Q01): Wikipedia en español de MessIRve (casos construidos) y
    # RAGQuAS (negativos construidos). Solo se leen con `ensure_file`.
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00000-of-00011.parquet",
        language="es",
        sha256="83c51c6a8b858d249baadf3939e79af9c4a9330e747c7f44a3a2dba431bb08f9",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00001-of-00011.parquet",
        language="es",
        sha256="6ddc6fcc09a7aab9bdc63f8bef20a4cf484c53e1896c7d587e6587877326dd28",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00002-of-00011.parquet",
        language="es",
        sha256="02d2fcb81afc816fdb1e6b8e37502d04c3be979c983e01be3944b7f77e99541a",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00003-of-00011.parquet",
        language="es",
        sha256="32f6081e9a562dbe58900e123623820db318f32e3724dc7b653bdeacb5091f39",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00004-of-00011.parquet",
        language="es",
        sha256="46b2606719ce45f270bb87e44f0d1aba8c522fcdd2abfd9dcfcf451c97ab7e03",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00005-of-00011.parquet",
        language="es",
        sha256="43c63b133669d6b626502f2e1baf881790178583676f5beb373bd65bc5fd79f8",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00006-of-00011.parquet",
        language="es",
        sha256="4226ad5e42e3423b440f602a199a6435297567d15e82ecb1ca35e34b0107d92d",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00007-of-00011.parquet",
        language="es",
        sha256="d52ca9e4f7f58836b21f2bb9a13cf0832603973065f107e30415dd03cfe16318",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00008-of-00011.parquet",
        language="es",
        sha256="a8f2afdba72e08d9b308f9f16db197d8ca3febaacf45f730c7b933862777f86d",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00009-of-00011.parquet",
        language="es",
        sha256="4f0180a88805f8201ef6efa60f9f16030ed9b10757bd48aea44ca952e0e627e9",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    ExternalFile(
        dataset_id="eswiki-corpus",
        relative_path="eswiki_corpus/data/corpus-00010-of-00011.parquet",
        language="es",
        sha256="7e12b7d0d5a58ddcaee27d5b8c4cd6eaab9d7b73c00f2ea71f5bc094884ab91e",
        source="HF MessIRve corpus (eswiki 2024-04-01, revisión fe9f26a), descargado 2026-12-03",
    ),
    # RAGQuAS (CC BY-NC-SA 4.0): ya lo leía `es_pdf_sample`; el ciclo Q fija su hash.
    ExternalFile(
        dataset_id="ragquas",
        relative_path="ragquas/data/test-00000-of-00001.parquet",
        language="es",
        sha256="5a272dd41677a908cdd0ca28f637219107cb84c9d8709cf11a77ef35c4e2fa86",
        source="HF IIC RAGQuAS (test, revisión 55eb523), descargado 2026-12-04",
    ),
)


def default_root() -> Path:
    """Raíz de datos: entorno ``RAGMUR_EXTERNAL_BENCHMARKS`` o la ruta local."""
    env = os.environ.get("RAGMUR_EXTERNAL_BENCHMARKS")
    if env:
        return Path(env)
    return Path.home() / ".local" / "share" / "ragmur" / "external-benchmarks"


def _sha256(path: Path) -> str:
    """SHA-256 de un fichero, leído por trozos de 1 MiB."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def verify(root: Path | None = None, names: Collection[str] | None = None) -> list[str]:
    """Comprueba el registro; devuelve la lista de problemas (vacía si todo bien).

    `names` limita la comprobación a esos `dataset_id`; sin él se revisa todo.
    """
    base = root if root is not None else default_root()
    problems: list[str] = []
    for entry in REGISTRY:
        if names is not None and entry.dataset_id not in names:
            continue
        path = base / entry.relative_path
        if not path.is_file():
            problems.append(f"missing: {entry.relative_path}")
            continue
        actual = _sha256(path)
        if actual != entry.sha256:
            problems.append(
                f"hash mismatch: {entry.relative_path} (expected {entry.sha256}, got {actual})"
            )
    return problems


def r_datasets() -> frozenset[str]:
    """Conjuntos del ciclo R: todo el registro salvo los del ciclo Q."""
    return frozenset(entry.dataset_id for entry in REGISTRY) - Q_DATASETS


def ensure(root: Path | None = None, names: Collection[str] | None = None) -> None:
    """Falla con RegistryError si falta un fichero o un hash no coincide.

    Sin `names` comprueba los conjuntos del ciclo R (`r_datasets()`): las etapas
    R no necesitan los ficheros del ciclo Q, que sus cargadores comprueban uno
    a uno con `ensure_file`. Con `names` comprueba solo esos `dataset_id`.
    """
    problems = verify(root, r_datasets() if names is None else names)
    if problems:
        raise RegistryError("; ".join(problems))


def ensure_file(relative_path: str, root: Path | None = None) -> Path:
    """Comprueba un solo fichero del registro y devuelve su ruta absoluta.

    Falla con RegistryError si la ruta no está registrada, si falta o si su
    hash no coincide. Los cargadores de exámenes la usan antes de leer.
    """
    base = root if root is not None else default_root()
    entries = [entry for entry in REGISTRY if entry.relative_path == relative_path]
    if not entries:
        raise RegistryError(f"not registered: {relative_path}")
    path = base / relative_path
    if not path.is_file():
        raise RegistryError(f"missing: {relative_path}")
    actual = _sha256(path)
    if actual != entries[0].sha256:
        raise RegistryError(
            f"hash mismatch: {relative_path} (expected {entries[0].sha256}, got {actual})"
        )
    return path


def main(argv: list[str] | None = None) -> int:
    """Vuelca el registro como JSON con ``--print`` (para regenerar la tabla)."""
    parser = argparse.ArgumentParser(description="Registro de conjuntos externos del ciclo R.")
    parser.add_argument("--print", action="store_true", help="Volcar el registro como JSON.")
    args = parser.parse_args(argv)
    if not args.print:
        parser.print_help()
        return 2
    payload = [
        {
            "dataset_id": entry.dataset_id,
            "relative_path": entry.relative_path,
            "language": entry.language,
            "sha256": entry.sha256,
            "source": entry.source,
        }
        for entry in REGISTRY
    ]
    json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

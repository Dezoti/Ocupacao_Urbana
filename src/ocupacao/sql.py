"""Utilitários para montar SQL a partir de Python."""


def literal_sql(texto: str) -> str:
    """Escapa um texto como literal de string do Spark SQL (aspas simples)."""
    return "'" + texto.replace("\\", "\\\\").replace("'", "\\'") + "'"

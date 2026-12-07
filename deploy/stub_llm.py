"""LLM de mentira para el humo de `answer`: responde siempre lo mismo con una cita.

La frase copia una frase del documento de prueba, para que el veredicto no dependa de
cómo parafrasea el NLI. Habla el formato de OpenAI (`POST /v1/chat/completions`) para
que LiteLLM lo use con `openai/stub-model`. No es un modelo: sirve para probar el camino
completo (`answer` -> `core` real) sin gastar GPU ni un proveedor de pago.
"""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

ANSWER = "El plazo de entrega estándar es de 48 horas [1]."


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self) -> None:
        length = int(self.headers.get("content-length", "0"))
        self.rfile.read(length)
        body = json.dumps(
            {
                "id": "stub-1",
                "object": "chat.completion",
                "created": 0,
                "model": "stub-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": ANSWER},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 8, "total_tokens": 18},
            }
        ).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 9000), Handler).serve_forever()

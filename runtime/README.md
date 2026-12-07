# runtime

Image de base des agents (`garnison/runtime-python`).

- `0.1` : témoin (`stub.py`) qui démarre, émet un battement et s’arrête proprement.
  La boucle d’agent réelle arrive à l’étape 6.

```bash
docker build -t garnison/runtime-python:0.1 runtime/
```

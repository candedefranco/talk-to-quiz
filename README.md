# De la grabación al examen

Pipeline serverless en AWS que toma la grabación de una charla técnica y genera dos materiales para quienes asistieron:

- **un apunte** en Markdown para repasar, organizado por temas y con los ejemplos que se usaron en la charla;
- **un examen** multiple choice que solo pregunta lo que se explicó: cada pregunta se chequea contra el fragmento de la charla donde se dio.

Lo armé en el AWS Student Builder Group de la Universidad Austral para que el contenido de cada charla no quede enterrado en un video.

## Cómo funciona

```text
Grabación en S3 (raw-events/)
  │  evento de S3 vía EventBridge
  ▼
AWS Step Functions
  ├─► Amazon Transcribe (vocabulario personalizado) ──► espera con Wait + GetTranscriptionJob
  ├─► Lambda: divide la transcripción en bloques y los guarda en S3
  ├─► Map (máx. 3 en paralelo): Claude Haiku extrae los conceptos de cada bloque
  └─► En paralelo:
        ├─► Lambda: Claude Sonnet redacta el apunte
        └─► Lambda: Claude Sonnet genera el examen, se valida el formato
             y cada pregunta pasa por el contextual grounding de Bedrock Guardrails
  ▼
S3 (published-materials/<job>/): apunte.md, examen.md, examen.json
```

| Prefijo en el bucket | Qué guarda |
|---|---|
| `raw-events/` | Las grabaciones. Subir un archivo acá arranca el pipeline. |
| `transcripts/` | La salida de Transcribe. |
| `chunks/` | La transcripción dividida en bloques. |
| `extractions/` | Los conceptos extraídos de cada bloque. |
| `published-materials/` | El apunte y el examen finales. |
| `reports/` | Las preguntas descartadas y el motivo. |
| `metrics/` | Los tokens de cada llamada al modelo, para calcular el costo. |

## Requisitos

- Una cuenta de AWS con acceso a Claude Haiku 4.5 y Claude Sonnet 4.6 en Amazon Bedrock. Probado en `us-east-2`; ver [Acceso a Claude en Bedrock](#acceso-a-claude-en-bedrock).
- AWS CLI configurado con credenciales.
- Python 3.13 y Node.js (para el CLI de CDK, que se usa con `npx`).

## Acceso a Claude en Bedrock

En una cuenta nueva, antes de la primera llamada:

- **Formulario de caso de uso de Anthropic.** Se completa una sola vez por cuenta, desde la consola de Bedrock (al abrir un modelo de Anthropic) o con `aws bedrock put-use-case-for-model-access`. Sin eso, Bedrock responde *"Model use case details have not been submitted for this account"*. Después hay que esperar unos 15 minutos.
- **Cuotas.** Fijate en Service Quotas que la cuota de tokens por minuto del modelo no esté en 0. En la cuenta donde lo probé, todos los Claude desde la 4.7 en adelante venían con cuota 0, y el error no lo dice: el endpoint nuevo de Bedrock responde *"The model ... does not exist"* y Converse *"is not available for this account"*. Por eso el pipeline usa Haiku 4.5 y Sonnet 4.6.

Si tu cuenta tiene cuota para Claude 4.7 o posterior, podés cambiar los modelos en `cdk.json` y subir `anthropic` a 2.x. Con modelos anteriores a 4.7 tiene que quedarse en 1.x (ver `requirements-lambda.txt`).

## Puesta en marcha

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt

# Dependencias de las Lambdas (descarga las wheels para Linux arm64; no hace falta Docker)
./scripts/build_layer.sh

# Vocabulario personalizado de Transcribe (editá vocabulario/aws-tech-events.txt con los términos de tu charla)
python scripts/crear_vocabulario.py

# Solo la primera vez en la cuenta y la región
npx aws-cdk@2.1148.1 bootstrap

npx aws-cdk@2.1148.1 deploy
```

## Uso

1. Subí la grabación al bucket, en `raw-events/`. El nombre del bucket aparece en las salidas del deploy (`Bucket`).

   ```bash
   aws s3 cp mi-charla.m4a s3://<bucket>/raw-events/mi-charla.m4a
   ```

   Transcribe acepta archivos de hasta 2 GB. Si el video pesa más, sacale el audio:

   ```bash
   avconvert --preset PresetAppleM4A --source mi-charla.mp4 --output mi-charla.m4a
   ```

2. Seguí la ejecución en la consola de Step Functions (máquina `charla-a-examen`).
3. Descargá los materiales:

   ```bash
   aws s3 cp s3://<bucket>/published-materials/ ./resultados --recursive
   ```

4. Mirá los números de la corrida (tiempos, tokens, costo estimado y preguntas descartadas):

   ```bash
   python scripts/resultados.py
   ```

## Configuración

En `cdk.json`, dentro de `context`:

| Clave | Por defecto | Qué es |
|---|---|---|
| `idiomaTranscripcion` | `es-US` | Variante de español para Transcribe. |
| `vocabulario` | `aws-tech-events-vocab` | Vocabulario personalizado (vacío para no usar ninguno). |
| `modeloExtraccion` | `us.anthropic.claude-haiku-4-5-20251001-v1:0` | Modelo que extrae los conceptos de cada bloque. |
| `modeloRedaccion` | `us.anthropic.claude-sonnet-4-6` | Modelo que redacta el apunte y el examen. |
| `cantidadPreguntas` | `15` | Cuántas preguntas se le piden al modelo. |
| `umbralGrounding` | `0.75` | Puntaje mínimo de fundamentación para aceptar una pregunta. |

## Tests

```bash
python -m pytest
```

## Borrar todo

```bash
npx aws-cdk@2.1148.1 destroy
aws transcribe delete-vocabulary --vocabulary-name aws-tech-events-vocab
```

El bucket se borra junto con su contenido.

"""The services that can write a summary.

Each backend has a `model` name and a `complete(instructions, note)` method that
returns text. The rest of the app does not know which one is in use, so moving
between Oracle and Azure is a change of settings, not code.
"""
from flask import current_app

from .in_database import InDatabaseBackend

CONNECT_TIMEOUT = 5  # seconds
READ_TIMEOUT = 20  # seconds; below gunicorn's 30-second limit for a request
MAX_OUTPUT_TOKENS = 2000  # caps the cost of one summary; includes "thinking" tokens


class MockBackend:
    """Repeats the start of the note, so the portal works without a cloud account."""

    required_settings = ()

    def __init__(self, config):
        self.model = "mock"

    def complete(self, instructions, note):
        start = note if len(note) <= 300 else note[:300].rstrip() + "..."
        return f"Demo text, no AI was used. The note begins:\n{start}"


class OciBackend:
    """Oracle Cloud Infrastructure Generative AI, through Oracle's Python SDK."""

    required_settings = ("OCI_GENAI_REGION", "OCI_COMPARTMENT_ID", "OCI_GENAI_MODEL")

    def __init__(self, config):
        import oci

        region = config["OCI_GENAI_REGION"]
        self.models = oci.generative_ai_inference.models
        self.compartment_id = config["OCI_COMPARTMENT_ID"]
        # A model name, or a routing profile's OCID in regions such as Singapore
        # that send the request to a model in another region.
        self.model = config["OCI_GENAI_MODEL"]
        self.client = oci.generative_ai_inference.GenerativeAiInferenceClient(
            **self._credentials(oci, config.get("OCI_AUTH") or "resource_principal"),
            service_endpoint=f"https://inference.generativeai.{region}.oci.oraclecloud.com",
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            # Oracle's default keeps retrying for up to 10 minutes. The provider can press again.
            retry_strategy=oci.retry.NoneRetryStrategy(),
        )

    @staticmethod
    def _credentials(oci, method):
        if method == "config_file":  # a developer's computer
            return {"config": oci.config.from_file()}
        # On Oracle Cloud the server proves its own identity, so no key is stored.
        if method == "resource_principal":  # a container instance
            signer = oci.auth.signers.get_resource_principals_signer()
        elif method == "instance_principal":  # a virtual machine
            signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
        else:
            raise ValueError(f"Unknown OCI_AUTH: {method}")
        return {"config": {}, "signer": signer}

    def complete(self, instructions, note):
        m = self.models
        response = self.client.chat(m.ChatDetails(
            compartment_id=self.compartment_id,
            serving_mode=m.OnDemandServingMode(model_id=self.model),
            chat_request=m.GenericChatRequest(
                messages=[
                    m.SystemMessage(content=[m.TextContent(text=instructions)]),
                    m.UserMessage(content=[m.TextContent(text=note)]),
                ],
                max_completion_tokens=MAX_OUTPUT_TOKENS,
            ),
        ))
        choice = response.data.chat_response.choices[0]
        if choice.finish_reason.lower() != "stop":
            raise RuntimeError(f"The answer is incomplete: {choice.finish_reason}")
        return "".join(part.text for part in choice.message.content or [] if part.type == "TEXT")


class AzureOpenAIBackend:
    """Azure OpenAI in Microsoft Foundry, through the v1 Responses API."""

    required_settings = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_DEPLOYMENT")

    def __init__(self, config):
        from openai import OpenAI

        self.model = config["AZURE_OPENAI_DEPLOYMENT"]
        self.client = OpenAI(
            base_url=config["AZURE_OPENAI_ENDPOINT"].rstrip("/") + "/openai/v1/",
            api_key=config.get("AZURE_OPENAI_API_KEY") or self._managed_identity(),
            timeout=READ_TIMEOUT,
            max_retries=0,
        )

    @staticmethod
    def _managed_identity():
        # On Azure the server proves its own identity, so no key is stored.
        from azure.identity import DefaultAzureCredential, get_bearer_token_provider

        return get_bearer_token_provider(
            DefaultAzureCredential(), "https://ai.azure.com/.default"
        )

    def complete(self, instructions, note):
        response = self.client.responses.create(
            model=self.model,
            instructions=instructions,
            input=note,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False,  # otherwise Azure keeps the answer for 30 days
        )
        if response.status != "completed":
            raise RuntimeError(f"The answer is incomplete: {response.status}")
        return response.output_text


BACKENDS = {
    "mock": MockBackend,
    "oci": OciBackend,
    "oracle_database": InDatabaseBackend,
    "azure_openai": AzureOpenAIBackend,
}


def check_settings(config):
    """Stop the app at startup if the AI settings cannot work."""
    name = config.get("AI_BACKEND") or "mock"
    if name not in BACKENDS:
        raise ValueError(f"AI_BACKEND is '{name}'. Use one of: {', '.join(BACKENDS)}.")
    missing = [key for key in BACKENDS[name].required_settings if not config.get(key)]
    if missing:
        raise ValueError(f"AI_BACKEND={name} also needs: {', '.join(missing)}.")


def get_backend(app=None):
    """Return the chosen backend, connecting on first use and then reusing it."""
    app = app or current_app
    if "ai_backend" not in app.extensions:
        name = app.config.get("AI_BACKEND") or "mock"
        app.extensions["ai_backend"] = BACKENDS[name](app.config)
    return app.extensions["ai_backend"]

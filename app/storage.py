"""Where the content of medical files is kept.

`STORAGE_BACKEND` picks the place: `local` (a folder, for development only),
`oci` (Oracle Object Storage) or `azure_blob`. Each one has the same three
methods, so moving between clouds is a change of settings, not code.
The bucket stays private: only this app reads it, after checking who is asking.
"""
from pathlib import Path

from flask import current_app


class LocalStorage:
    required_settings = ()

    def __init__(self, config):
        self.folder = Path(config.get("STORAGE_LOCAL_PATH") or "instance/files")

    def save(self, key, content, content_type):
        path = self.folder / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def read(self, key):
        return (self.folder / key).read_bytes()

    def delete(self, key):
        (self.folder / key).unlink(missing_ok=True)


class OciStorage:
    required_settings = ("OCI_STORAGE_REGION", "OCI_STORAGE_NAMESPACE", "OCI_STORAGE_BUCKET")

    def __init__(self, config):
        import oci

        from .ai.backends import OciBackend

        self.error = oci.exceptions.ServiceError
        self.place = (config["OCI_STORAGE_NAMESPACE"], config["OCI_STORAGE_BUCKET"])
        # The server proves its identity the same way as for the AI service.
        login = OciBackend._credentials(oci, config.get("OCI_AUTH") or "resource_principal")
        login["config"] = {**login["config"], "region": config["OCI_STORAGE_REGION"]}
        self.client = oci.object_storage.ObjectStorageClient(**login, timeout=(5, 20))

    def save(self, key, content, content_type):
        self.client.put_object(*self.place, key, content, content_type=content_type)

    def read(self, key):
        try:
            return self.client.get_object(*self.place, key).data.content
        except self.error as error:
            if error.status == 404:
                raise FileNotFoundError(key) from error
            raise

    def delete(self, key):
        try:
            self.client.delete_object(*self.place, key)
        except self.error as error:
            if error.status != 404:
                raise


class AzureBlobStorage:
    required_settings = ("AZURE_STORAGE_ACCOUNT_URL", "AZURE_STORAGE_CONTAINER")

    def __init__(self, config):
        from azure.core.exceptions import ResourceNotFoundError
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import ContainerClient

        self.missing = ResourceNotFoundError
        self.container = ContainerClient(
            config["AZURE_STORAGE_ACCOUNT_URL"],
            config["AZURE_STORAGE_CONTAINER"],
            # Without a key, the server uses its managed identity.
            credential=config.get("AZURE_STORAGE_KEY") or DefaultAzureCredential(),
        )

    def save(self, key, content, content_type):
        from azure.storage.blob import ContentSettings

        self.container.upload_blob(
            key, content, content_settings=ContentSettings(content_type=content_type)
        )

    def read(self, key):
        try:
            return self.container.download_blob(key).readall()
        except self.missing as error:
            raise FileNotFoundError(key) from error

    def delete(self, key):
        try:
            self.container.delete_blob(key)
        except self.missing:
            pass


BACKENDS = {"local": LocalStorage, "oci": OciStorage, "azure_blob": AzureBlobStorage}


def check_settings(config, production):
    """Stop the app at startup if files could not be kept safely."""
    name = config.get("STORAGE_BACKEND") or "local"
    if name not in BACKENDS:
        raise RuntimeError(f"STORAGE_BACKEND is '{name}'. Use one of: {', '.join(BACKENDS)}.")
    if production and name == "local":
        raise RuntimeError("Set STORAGE_BACKEND to oci or azure_blob before running in production.")
    missing = [key for key in BACKENDS[name].required_settings if not config.get(key)]
    if missing:
        raise RuntimeError(f"STORAGE_BACKEND={name} also needs: {', '.join(missing)}.")


def get_storage():
    """The chosen storage, connected on first use and then reused."""
    app = current_app
    if "storage" not in app.extensions:
        app.extensions["storage"] = BACKENDS[app.config.get("STORAGE_BACKEND") or "local"](app.config)
    return app.extensions["storage"]


def delete_contents(keys):
    """Delete files whose database rows are already gone.

    A failure is logged with the key, so that someone can finish the job by hand.
    """
    for key in keys:
        try:
            get_storage().delete(key)
        except Exception as error:  # each SDK has its own error types
            current_app.logger.error("Could not delete stored file %s: %s", key, type(error).__name__)

# Running MediConnect on Oracle Cloud

```
Browser ── HTTPS ──> Load balancer + web application firewall     public subnet
                        │ port 8000, inside the network only
                        v
                     Two container instances with the app          private subnet
                        │ service gateway (Oracle's own network)
                        ├──> Autonomous Database       patients, appointments, notes
                        ├──> Object Storage            medical files, private bucket
                        └──> Generative AI             note summaries
                        │ NAT gateway (outgoing only)
                        └──> Identity domain           sign-in and roles
```

Only the load balancer has a public address. The app proves who it is to storage and AI with its own identity (a resource principal), so no key is stored for them.

| File | What it is for |
|---|---|
| `policies.txt` | What the app's containers may do, and nothing more |
| `database.sql` | Creates the app's own database account, and shows live data for checking |
| `build-image.sh` | Builds the image in Cloud Shell and uploads it to Container Registry |
| `get-certificate.sh` | Gets a free HTTPS certificate for a DuckDNS address |
| `container.py` | Runs `init-db`, `seed`, `verify-provider` or `ai check` once, or adds a second copy of the app |

## Settings for the container instance

`.env.example` explains each one. These are the values that belong to Oracle:

| Name | Value |
|---|---|
| `SECRET_KEY` | 64 random characters. Every copy of the app needs the same one |
| `DATABASE_URL` | `oracle+oracledb://mediconnect:PASSWORD@adb` |
| `DATABASE_DSN` | The **TLS** connection string of the database, starting with `(description=` |
| `STORAGE_BACKEND` | `oci` |
| `OCI_STORAGE_REGION` | Region identifier, such as `ap-osaka-1` |
| `OCI_STORAGE_NAMESPACE` | The tenancy's Object Storage namespace |
| `OCI_STORAGE_BUCKET` | `mediconnect-files` |
| `AUTH_MODE` | `oidc` |
| `OIDC_DISCOVERY_URL` | `https://DOMAIN_URL/.well-known/openid-configuration` |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | From the confidential application |
| `OIDC_SCOPES` | `openid profile email get_groups` |
| `OIDC_ROLE_CLAIM` | `groups` |
| `OIDC_PROVIDER_VALUE` | `Provider`, the name of the group for healthcare providers |
| `AI_BACKEND` | `oci` |
| `OCI_GENAI_REGION` | A region that hosts the model, such as `ap-osaka-1` |
| `OCI_COMPARTMENT_ID` | The compartment's OCID |
| `OCI_GENAI_MODEL` | `openai.gpt-oss-120b` |

`APP_ENV=production` and `PORT=8000` are already in the image. `OCI_AUTH` can stay empty, because its default fits container instances.

## Known limits

- Container Instances do not add copies by themselves when traffic rises. A second copy is added with `container.py copy`. For automatic scaling, the same image can run on Oracle's Kubernetes service.
- Anyone who may open the container instance in the console can read its settings, including the database password. For real patients, move the secrets to Oracle Vault.
- The certificate lasts 90 days and is renewed by hand.
- Nothing here has run on a live Oracle account yet. The scripts were tested against stand-ins on a computer, and the app against a local Oracle Database.

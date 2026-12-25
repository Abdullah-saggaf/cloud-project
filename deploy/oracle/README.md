# Running MediConnect on Oracle Cloud

There are two ways to run the app. They share the database, file storage, sign-in and load balancer.

| | Always Free account | Trial credit or paid account |
|---|---|---|
| Servers | Two virtual machines, set up by `vm.sh` | Two container instances, managed by `container.py` |
| Web firewall | OWASP ModSecurity on each machine | Oracle Web Application Firewall on the load balancer |
| AI | Inside the database (`AI_BACKEND=oracle_database`) | Generative AI (`AI_BACKEND=oci`) |

```
Browser ── HTTPS ──> Load balancer                               public address
                        │ port 8080, inside the network only
                        v
                     Two machines: web firewall, then the app    no way in from the internet
                        ├──> Autonomous Database       patients, appointments, notes, AI
                        ├──> Object Storage            medical files, private bucket
                        └──> Identity domain           sign-in and roles
```

The app proves who it is to storage and AI with its own identity, so no key is stored for them.

| File | What it is for |
|---|---|
| `policies.txt` | What the app's servers may do, and nothing more |
| `database.sql` | Creates the app's own database account, and shows live data for checking |
| `get-certificate.sh` | Gets a free HTTPS certificate for a DuckDNS address |
| `settings.py`, `settings.env` | Asks for the app's settings for a virtual machine and saves them in Cloud Shell |
| `create-vm.sh` | Creates a virtual machine, free or on trial credit, and tries for up to 40 minutes when Oracle has no room |
| `vm.sh`, `vm/` | Sets up a virtual machine from Cloud Shell, tests its database, sign-in and storage (`check`), and runs `init-db`, `seed`, `ai train`, `ai check` or `verify-provider` on it |
| `build-image.sh`, `container.py` | The same for container instances |

## Settings

`.env.example` explains each one. These are the values that belong to Oracle:

| Name | Value |
|---|---|
| `SECRET_KEY` | 64 random characters. Every copy of the app needs the same one |
| `DATABASE_URL` | `oracle+oracledb://mediconnect:PASSWORD@adb` |
| `DATABASE_DSN` | The **TLS** connection string of the database, starting with `(description=` |
| `STORAGE_BACKEND` | `oci` |
| `OCI_STORAGE_REGION` | Region identifier, such as `ap-batam-1` |
| `OCI_STORAGE_NAMESPACE` | The tenancy's Object Storage namespace |
| `OCI_STORAGE_BUCKET` | `mediconnect-files` |
| `AUTH_MODE` | `oidc` |
| `OIDC_DISCOVERY_URL` | `https://DOMAIN_URL/.well-known/openid-configuration` |
| `OIDC_ISSUER` | `https://identity.oraclecloud.com/`, with the last slash. It is the same for every domain |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | From the confidential application |
| `OIDC_SCOPES` | `openid profile email get_groups` |
| `OIDC_ROLE_CLAIM` | `groups` |
| `OIDC_PROVIDER_VALUE` | `Provider`, the name of the group for healthcare providers |
| `AI_BACKEND` | `oracle_database`, or `oci` for Generative AI, which also needs the last three |
| `OCI_GENAI_REGION` | The region that receives the request, such as `ap-batam-1` |
| `OCI_COMPARTMENT_ID` | The compartment's OCID |
| `OCI_GENAI_MODEL` | `openai.gpt-oss-120b`, or a routing profile's OCID in regions such as Batam |

`APP_ENV=production` and `PORT=8000` are already in the image. `OCI_AUTH` is `instance_principal` on a virtual machine. On a container instance it can stay empty.

## HTTPS on the load balancer

- The default cipher suite did not fit a listener limited to TLS 1.2 and 1.3. `oci-fips-tls-12-13-ssl-cipher-suite-v3` works.
- The console's form for a listener may show no field for rule sets. This adds the listener that sends HTTP to HTTPS, once a rule set named `to_https` holds the redirect:

```
LB=LOAD_BALANCER_OCID
oci lb backend-set list --load-balancer-id "$LB" --query 'data[].name'
oci lb listener create --load-balancer-id "$LB" --name http --protocol HTTP --port 80 \
  --default-backend-set-name BACKEND_SET --rule-set-names '["to_https"]' --wait-for-state SUCCEEDED
```

## Known limits

- Neither way adds servers by itself when traffic rises. For automatic scaling, the same image can run on Oracle's Kubernetes service.
- An Always Free account cannot make a NAT gateway, so its machines need public addresses to reach the sign-in service. Their network security group lets only the load balancer in.
- The database settings are stored on the server: in a file only its administrator can read, or in the container instance's settings in the console. For real patients, move the secrets to Oracle Vault.
- The certificate lasts 90 days and is renewed by hand.
- The virtual machine way runs on a live Oracle account since 25 December 2026, with trial credit for the machines. The container instance way has only been tested against stand-ins on a computer.

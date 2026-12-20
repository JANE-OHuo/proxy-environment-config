# Environment policy

The stock Windows setup keeps the native Verge mode controls and uses the same policy compiler as the Linux Docker package. Input subscriptions and loopback credentials are local to the installation. The image carries the compiler and Windows companion sources.

## Docker

```sh
docker load -i clash-verge-environment-0.4.2-docker.tar
docker run --rm --network none -v "/absolute/profile/folder:/input:ro" clash-verge-environment:0.4.2 rule /input/profile.yaml > profile-policy.yaml
```

Use `global` or `direct` to render another mode. An optional third argument points to a custom whitelist, for example `/input/whitelist.txt`. The rendered profile contains credentials if the input contains them. Store the output with the same access restrictions as the original file.

The image is an offline compiler for linux/amd64. Windows process discovery, system routing and browser protection run on the Windows host. The supplied route test uses an isolated mihomo core and only loopback endpoints.

```sh
node --test environment-policy/routing.test.mjs
python environment-policy/runtime-test.py path/to/verge-mihomo.exe
docker build -t clash-verge-environment:0.4.2 environment-policy
```

## Stock Windows setup

The [guided Windows deployment package](../windows/README.md) installs or updates the Windows companion for the current user.

For manual setup, install Clash Verge Rev 2.5.10, Python 3.11 or later and Node.js. Run `npm install --ignore-scripts` from the repository root. Import and activate a subscription and enable its loopback-only controller in Verge. Configure the executable paths in `host-setup.py` and `desktop_backend.py` if needed. Run `host-setup.py prepare`, then `host-setup.py stage`. Restart Verge to load the policy. Install the desktop companion, run `startup_recovery.py` with the path to Verge and check `host-setup.py report`. Once the routing check passes, run `chrome-policy.py enable` to apply and verify the managed settings for the current user's Chrome.

Use Install.cmd for managed installations and Versions.cmd to switch releases. For an unmanaged installation only, use `install-desktop.py` to install the monitor and desktop controls without replacing existing model settings or observation files. Set up a Python virtual environment under the chosen agent directory before registering `verge-hud.bat`. Per-machine profiles, controller credentials, provider keys and observation history belong in the runtime folders.

The local bridge listens on 17897. Native Global mode exposes only the validated proxy group. Chrome uses the same proxy in Direct mode, and gets explicitly whitelisted destinations in Rule mode. When the expected live rules or local bridge are unavailable, Chrome navigation configured to use the bridge fails. The existing native TUN remains a separate coverage boundary for other processes.

Set the Windows login shortcut to a supported base `pythonw.exe` with arguments `-B "%LOCALAPPDATA%\ClashEnvironment\startup_recovery.py" "<path to clash-verge.exe>"`. The helper starts the relay and checks the core. It retries Verge once when TUN and auto-launch are enabled, the service is running, no core process exists, and the stock startup log records the runtime-configuration failure for the current process. Diagnostics go to `startup-recovery.log` in the same directory. Run with `--verify-only` to perform the readiness check.

The protected Chrome shortcut uses a separate browser profile. Default Chrome requires permission to write its managed settings.

Set Verge's native Startup Script to `verge-hud.bat` in the Network Agent folder. The desktop shortcut can also launch the HUD. The HUD calls local Python functions for status, the egress probe, relay repair and model requests. Ollama models are discovered locally. Cloud keys saved in Model Settings use Windows DPAPI for the current user. Cloud requests go through the protected loopback inlet. Model replies provide diagnostic advice.

Add a custom model in Model Settings using its OpenAI-compatible HTTPS base URL or full `/chat/completions` URL, its model ID and its bearer API key. Multiple models at the same API address share that key. Removing a custom model deletes its HUD entry. Removing a preset or discovered Ollama model hides it from the HUD and allows restoring it in Model Settings.

The Windows login helper starts the Chrome relay. Its status and the current user's managed Chrome proxy setting appear in Internal Observations. The HUD context menu can repair the relay on demand. Detect Egress reports the address Cloudflare sees through the Chrome relay. The DNS IP row records the resolver observed by the host probe. Hover over the host egress row for the last observed change and its timestamp.

Refresh Observations requests an immediate host sample. The scheduled external sample runs at a 60-second cadence and makes separate requests to ip-api, Cloudflare, edns.ip-api and Google's gstatic connectivity service. The local sampler refreshes controller data about once per second and stores observations in `data/observe.db` under the Network Agent directory. It prunes expired samples and verdicts at startup and daily, using the configured retention window.

The DNS and WebRTC UDP check starts a temporary Chrome profile under the installed Chrome policies. It queries edns.ip-api three times and uses Google and Cloudflare STUN servers to gather UDP ICE candidates. Resolver geography is checked against the configured countries. The result covers those destinations and the sampled browser session. The HUD retains the latest result until it closes.

In the HUD's detailed view, choose 直连白名单. All local subscriptions share the list, which is stored in Verge's global Merge. The editor accepts exact domains, domain suffixes and single-host IP addresses. Save applies the list to the running core. Chrome uses the same effective rules, and recognized AI destinations keep priority. The list grants direct access in Rule mode.

Drag the HUD by its header or a blank area. Double-click the header to switch between compact and detailed views. The controls and the feedback line stay available in both views; the detailed view adds Agent replies. When docked, the HUD folds into a small tab after the pointer leaves. Settings windows keep it open while they are active. Run `python environment-policy/hud-test.py` on Windows to check the layout and screen coordinates with a local mock backend.

The bridge can restore a missing or factory-default managed extension file from its local bundle. A successfully restored file becomes active when Verge next rebuilds its runtime. Local backups include the private profiles and must stay on the machine. Custom edits are preserved.

The policy requires static proxy nodes with validated protocol and no externally defined chain. Provider-only profiles require further support.

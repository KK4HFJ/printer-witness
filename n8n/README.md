# Email alerts with n8n

`machine-watch.json` is an n8n workflow. The checker posts its verdict to it, and it decides when to send an email.

| What happened | When the email goes out |
|---|---|
| Not moving, or hot | Right away |
| Stray movement | After 2 more minutes |
| Blind | After 3 minutes |
| No word from the checker at all | After about 10 minutes |
| Back to normal | After 1 minute of normal |

You get one email when a problem starts and one when it ends.

## Set it up

1. **Make a data table** in n8n named `machine_watch`, with these columns:

   | Column | Type |
   |---|---|
   | machine | string |
   | name | string |
   | key_hash | string |
   | watch_silence | boolean |
   | verdict | string |
   | why | string |
   | since | date |
   | last_seen | date |
   | open_alert | string |
   | opened_at | date |

2. **Make a key** on the computer that runs the checker, and its hash:

       KEY=$(openssl rand -hex 32); echo "key: $KEY"; printf %s "$KEY" | sha256sum

3. **Add one row** to the table. Leave the other columns empty.

   | Column | Value |
   |---|---|
   | machine | `printer` |
   | name | `The printer`, or whatever the emails should call it |
   | key_hash | The hash from step 2, not the key |
   | watch_silence | true |

4. **Import `machine-watch.json`.** In "Send the email", choose your email account and fill in both addresses. At the top of
   "Apply the rules", set your time zone. If a data table node shows no table, choose `machine_watch` there.
5. **Publish the workflow,** and copy the production address from "Reading in".
6. **Put the address and the key** in the checker's `.env`, then restart the checker:

       ALERT_URL=https://your-n8n-address/webhook/machine-watch
       ALERT_KEY=the-key-from-step-2

The address must start with `https://`. n8n keeps only the hash, so keep the key in `.env` and nowhere else.

The waiting times are at the top of "Apply the rules". To watch a second machine, add a row with its own key.

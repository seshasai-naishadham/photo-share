# Photo Share

Publish a photo folder as a public, temporary S3 static website with one command.
The uploader makes a unique bucket, generates a responsive gallery, creates an
S3 expiration rule, and installs an hourly local cleanup job.

> **Important:** Your photos and their metadata are public to anyone who can
> obtain or discover the URL. S3 website endpoints use **HTTP, not HTTPS**.
> Do not use this for private or sensitive photos.

> **Deletion is not guaranteed at exactly 48 hours.** S3 lifecycle expiration is
> evaluated using UTC day boundaries and runs asynchronously. It deletes objects,
> not buckets. The local job deletes an expired bucket only after it becomes
> empty, and only while the computer, scheduler, and credentials are available.
> Visitors may have already downloaded or cached images. For a strict deletion
> deadline or secure access, this architecture is not sufficient.

## Architecture

```mermaid
flowchart LR
  F[Local photo folder] --> P[Python publisher]
  P -->|Create, configure, upload| B[(S3 album bucket)]
  P -->|Install hourly job| S[Local scheduler]
  V[Visitors] -->|Public HTTP| B
  L[S3 lifecycle] -->|Asynchronously expires objects| B
  S -->|Delete expired, tagged, empty buckets| B
```

See [architecture details](docs/architecture.md).

## Prerequisites

- Python 3.12 and pip. On Windows install Python from
  [python.org](https://www.python.org/downloads/windows/) and enable the
  Python launcher. On macOS install Python 3.12 from
  [python.org](https://www.python.org/downloads/macos/). On Linux install
  Python 3.12, its `venv` package, and pip using your distribution's instructions.
- [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html).
- An AWS account with billing enabled, an enabled commercial AWS Region, and
  IAM permissions below. S3 costs money; see **Costs**.
- Windows Task Scheduler, a macOS logged-in user session with `launchctl`, or
  a running Linux cron service and `crontab`.
- An internet connection and credentials that remain usable by the scheduled
  job. The computer must be on; on Windows the task normally runs only while
  the creating user is logged in. The macOS LaunchAgent also requires the user
  to be logged in. Sleeping, being offline, expired credentials, or a stopped
  scheduler delays cleanup.

## AWS account setup

AWS recommends temporary credentials through IAM Identity Center or an IAM
role where practical. For a first-time personal setup, an IAM user with access
keys is also possible, but keys are long-lived and require careful handling.

1. Sign in to the [AWS Console](https://console.aws.amazon.com/) as an
   administrator. Do not use the root account for routine operations.
2. Open **IAM → Policies → Create policy → JSON**. Paste the policy below,
   review it, and create it, for example as `PhotoShare`.
3. Open **IAM → Users → Create user**. Create a user named `photo-share`.
   Console access is not needed for this user. Attach the `PhotoShare` policy.
4. Open the user's **Security credentials → Create access key**. Choose the
   command-line use case and follow the warnings. Copy the access key ID and
   secret access key to a secure location. The secret is only shown at creation.
   Never paste keys into source files, `.env`, Git, logs, or messages.
5. In a terminal, configure the user locally:

   ```sh
   aws configure --profile photo-share
   ```

   Enter the access key ID and secret, your chosen Region such as `ap-south-1`,
   and `json` as the output format. Verify access:

   ```sh
   aws sts get-caller-identity --profile photo-share
   ```

6. Put `AWS_PROFILE=photo-share` in `.env` as described below, so the hourly
   job uses the same profile. Protect the AWS credentials files with OS access
   controls, rotate keys, and delete keys when no longer needed.

### Example IAM policy

The application requires account-wide bucket listing to discover candidates;
bucket/object operations are restricted to `photos-*`. This is a practical
starting policy for this implementation, not a guarantee of absolute least
privilege for your environment. It allows creating public bucket policies and
deleting matching empty buckets, so use a dedicated account or carefully
scope and review it. It also permits `PutObject` under matching buckets. Avoid
other important buckets with the same prefix. The code checks the current
account, management tags, expiry, and emptiness before cleanup.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListBuckets",
      "Effect": "Allow",
      "Action": "s3:ListAllMyBuckets",
      "Resource": "*"
    },
    {
      "Sid": "ManageAlbumBuckets",
      "Effect": "Allow",
      "Action": [
        "s3:CreateBucket",
        "s3:DeleteBucket",
        "s3:GetBucketTagging",
        "s3:PutBucketTagging",
        "s3:PutLifecycleConfiguration",
        "s3:PutBucketPublicAccessBlock",
        "s3:PutBucketWebsite",
        "s3:PutBucketPolicy",
        "s3:ListBucket",
        "s3:ListBucketVersions"
      ],
      "Resource": "arn:aws:s3:::photos-*"
    },
    {
      "Sid": "UploadAlbumObjects",
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:AbortMultipartUpload",
        "s3:ListMultipartUploadParts"
      ],
      "Resource": "arn:aws:s3:::photos-*/*"
    }
  ]
}
```

`sts:GetCallerIdentity` identifies the active account and does not require an
explicit allow. Organizational SCPs, permissions boundaries, bucket ownership,
Region restrictions, and account/organization-level S3 Block Public Access can
still prevent publication. **Do not disable account-wide security controls
without administrator approval.** This project relaxes only the new bucket's
public *policy* block and keeps public ACLs blocked. Public bucket policies
are necessary for an S3 website.

## Installation

Create a GitHub repository containing these files, then replace the URL below
with your own repository URL. On macOS or Linux:

```sh
git clone <your-repository-url> photo-share
cd photo-share
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows PowerShell, use these commands instead:

```powershell
git clone <your-repository-url> photo-share
cd photo-share
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If PowerShell blocks activation, use the venv's executable directly instead:
`.\.venv\Scripts\python.exe share_album.py ...`. Follow your organization's
PowerShell policy rather than changing it blindly.

## Configuration

Open `.env` in a text editor:

```dotenv
AWS_REGION=ap-south-1
BUCKET_PREFIX=photos
RETENTION_DAYS=2
AWS_PROFILE=photo-share
```

`BUCKET_PREFIX` must be `photos` or begin with `photos-` and contain lowercase
letters, digits, and hyphen-separated segments. `RETENTION_DAYS` must be a
positive integer; changing it affects newly created albums only. Existing
environment variables take precedence over `.env`. Do not put secret keys in
`.env`; `.env` is ignored by Git. Scheduled jobs do not reliably inherit
temporary environment variables from your terminal; use a durable profile
available to the same OS user, and refresh SSO or temporary credentials.

## Upload your first album

Use a lowercase, hyphen-separated album name and a folder with JPG, JPEG, PNG,
GIF, WebP, or HEIC photos. Subfolders are scanned recursively; symlinked files
are excluded.

macOS or Linux:

```sh
python share_album.py --album-name "goa-trip" --source-path "/home/user/photos/goa"
```

Windows:

```powershell
python share_album.py --album-name "goa-trip" --source-path "C:\Users\you\Pictures\Goa"
```

The script generates thumbnails locally, creates a uniquely named bucket, and
prints an **Album URL** to share. It installs or refreshes one hourly cleanup
job for the current checkout. Do not move or delete the checkout or virtual
environment while jobs are needed. A failure during bucket configuration
triggers an attempt to delete the new empty bucket; if that fails, inspect the
logged bucket manually. A failed upload may leave a partially populated public
bucket until lifecycle expiration; its name is logged. Review `logs/app.log`.
Do not treat a failed upload as private.

## Viewing and downloading

Open the printed URL in a modern browser. Click a thumbnail to open the
lightbox, use the buttons or left/right arrow keys, press Escape or Close to
exit, and choose **Download original**. The gallery uses optimized JPEG
thumbnails; compatible formats show the full original in the lightbox. For
HEIC, the lightbox uses a resized JPEG preview for browser compatibility while
the download is the unchanged original HEIC. Animated GIF thumbnails are
static, but the original can animate in the viewer. Original files, including
EXIF/location metadata, are uploaded unchanged. Remove metadata beforehand if
you do not wish to share it.

### Example screenshots

_Placeholder: add screenshots of the desktop grid and mobile lightbox here._

## Cleanup

The default lifecycle rule expires current objects after two days, measured
per object, using S3's UTC-day rounding and asynchronous processing. Some
objects may disappear before others, and an album may briefly be incomplete.
The publisher tags each bucket with its expected expiry and schedules
`cleanup.py` hourly. The cleanup job lists account buckets and only deletes
ones that:

1. Have the `photos-` prefix and the project's management and expiry tags.
2. Are past the tagged expiry time.
3. Are owned by the active AWS account and have no current objects, object
   versions, or delete markers.

The utility does **not** forcibly delete objects or versions. If lifecycle is
delayed, versioning is enabled, or someone adds files, the bucket is skipped.
Incomplete multipart uploads or other AWS restrictions may prevent deletion;
the error is logged and a later run retries. Run manually at any time:

```sh
python cleanup.py
```

Check `logs/app.log` for errors and skipped buckets. Inspect remaining buckets
in the S3 console, including all versions and multipart uploads. If you choose
to remove data manually, verify the bucket and contents first.

On Windows, find the `PhotoShareCleanup-...` task in Task Scheduler. On macOS,
find the `com.photo-share.cleanup.*.plist` file in `~/Library/LaunchAgents`.
To remove one after all desired cleanup is complete, replace the example label
below with the exact filename (without `.plist`):

```sh
launchctl bootout "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.photo-share.cleanup.REPLACE.plist"
rm "$HOME/Library/LaunchAgents/com.photo-share.cleanup.REPLACE.plist"
```

On Linux, inspect `crontab -l` for the `# photo-share-...` line and remove only
the matching line after cleanup is complete. The hourly job is tied to this
checkout and the Python executable used to publish. On macOS it also runs at
login; launchd may defer a run while the Mac is asleep.

## Testing and quality checks

```sh
python -m pytest
python -m flake8 .
python -m black --check .
python -m ruff check .
```

The tests use local files and mocks, not a live AWS account. The optional GitHub
Actions workflow runs the same checks on pushes and pull requests; it does not
deploy, use AWS credentials, or perform cleanup.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| Folder or images not found | Check the absolute path and supported extensions; a corrupt image fails publication. |
| Credentials missing or expired | Run `aws sts get-caller-identity --profile photo-share`; refresh the profile and verify the scheduled user's access. |
| Access denied when configuring bucket | Review the policy, SCPs, Region, and account/organization public access blocks. Do not weaken controls without approval. |
| Bucket already exists | Retry. Bucket names include a random suffix but S3 names are global. |
| Scheduler installation failed | Check Task Scheduler on Windows, the logged-in user session and `launchctl` on macOS, or cron and `crontab` on Linux. Check permissions and logs. |
| Album URL gives 403 | Check public access restrictions and bucket policy; allow for AWS propagation. |
| Album is incomplete | An upload failed or lifecycle began expiring objects. Check logs and recreate if needed. |
| Bucket remains | Confirm its tags, expiry, objects, versions, scheduler, credentials and log. Cleanup intentionally never empties buckets. |
| HEIC cannot be viewed locally | The site uses a JPEG preview; open the downloaded HEIC with a compatible app. |

## Costs

S3 has no charge for the bucket itself, but charges for stored original and
thumbnail bytes, PUT/GET/LIST requests, lifecycle transitions where applicable,
and data transfer out to visitors. Small request charges and transfer costs
depend on Region, volume, free-tier eligibility, and current pricing. Estimate
with the [AWS Pricing Calculator](https://calculator.aws/) and configure a
budget. Failed uploads or delayed cleanup can extend storage costs.

## Security notes

- Links are not passwords; buckets are publicly readable and discoverable.
- HTTP traffic can be observed or modified in transit. This is unsuitable for
  confidential material, credentials, or strict privacy requirements.
- Never enable versioning or add unrelated files to these temporary buckets:
  the safe cleanup utility intentionally refuses to empty them.
- Enabling a public policy changes the security posture of that bucket.
  Account-level policy may block it; the tool never changes account settings.
- Once shared, copied or downloaded photos cannot be recalled.
- S3 bucket names can be claimed by someone else after deletion. Stop using
  expired links, and do not assume an old URL still belongs to you.

## Future enhancements

- CloudFront for HTTPS and caching, with a redesigned private-origin policy.
- Custom domain and certificate.
- Real authentication/password protection via an appropriate hosting/backend
  architecture (not possible with an S3 static website alone).
- GitHub Actions for deployment or scheduled cleanup using short-lived OIDC
  credentials, subject to your security policies and workflow scheduling delays.
- A persistent shared bucket with album prefixes can reduce bucket churn, but
  requires a different isolation and cleanup design.

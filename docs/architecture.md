# Architecture

## System design

Each invocation creates one unique, public, unversioned general-purpose S3
bucket. The Python process runs locally; S3 serves static content. No server,
database, or AWS compute service is required.

```mermaid
sequenceDiagram
    participant U as User
    participant P as Local publisher
    participant S as S3
    participant J as Local hourly job
    U->>P: Select folder and album name
    P->>P: Validate, create thumbnails, install schedule
    P->>S: Create bucket, tags, lifecycle, website, policy
    P->>S: Upload gallery, thumbnails and originals
    P-->>U: Public HTTP website URL
    Note over S: Lifecycle expires objects asynchronously
    J->>S: List buckets, verify tags, expiry and emptiness
    J->>S: Delete an eligible empty bucket
```

## Responsibilities

| Component | Responsibility |
| --- | --- |
| `share_album.py` | Validate input, orchestrate local generation and upload. |
| `src/gallery_generator.py` | Copy originals; create safe JSON and responsive site assets and thumbnails. |
| `src/aws_manager.py` | Configure S3, upload files, check account identity and safely remove empty expired buckets. |
| `src/scheduler.py` | Install a per-user hourly Windows task, macOS LaunchAgent, or Linux cron entry. |
| `cleanup.py` | Run an independently repeatable cleanup pass. |
| S3 | Host public HTTP content and asynchronously expire objects. |

## Data flow and security

Original images are copied without transformation and uploaded with their
metadata. JPEG thumbnails are separate; HEIC files also have JPEG display
previews. The browser retrieves the public manifest, thumbnails, originals and
site files from the same bucket. Gallery strings are inserted as text, not HTML.

The user must explicitly authorize public bucket policies. The new bucket keeps
public ACLs blocked, but permits an anonymous `s3:GetObject` bucket policy.
Account/organization Block Public Access remains in force. S3 website URLs are
HTTP only. There is no authentication or HTTPS, and URLs are not secrets.
Publisher credentials must be scoped and are never uploaded.

## Cleanup lifecycle

| Stage | Action | Limitation |
| --- | --- | --- |
| Creation | Bucket is tagged with a UTC expiry and lifecycle rule. | Failure may require manual intervention; see logs. |
| Retention | S3 calculates expiration for each object. | UTC rounding and asynchronous execution mean more than exactly 48 hours. |
| Hourly job | The local job checks the bucket prefix, tags, active account, expiry and emptiness, including versions and delete markers. | Job requires the computer, scheduler, network and credentials to be available. |
| Deletion | Only empty eligible buckets are deleted. | Added objects, versions, multipart uploads, access denial or policies may delay deletion indefinitely. |

The cleanup operation never deletes objects. Failures are logged and surfaced
through a nonzero exit status. Old buckets with delayed lifecycle operations
remain candidates in future passes; changing `.env` retention does not rewrite
existing bucket tags or rules.

## Design alternatives

| Design | Benefits | Trade-offs |
| --- | --- | --- |
| Bucket per album (implemented) | Clear separation and per-album policy/lifecycle. | Bucket quotas, public-policy management, and separate bucket cleanup. |
| One bucket with album prefixes | Less bucket churn and simpler future CDN setup. | Different cleanup/permission model; one public policy affects all albums; bucket itself persists. |
| Scheduled GitHub Actions | Can run when the local computer is off. | Requires GitHub and secure AWS authentication; scheduled workflows can be delayed; outside the S3-and-local-only design. |

Neither S3 lifecycle nor a best-effort scheduler provides a strict 48-hour
deletion SLA. A strict deadline, HTTPS, or access control requires a different
architecture and operations model.

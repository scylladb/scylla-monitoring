# Scylla Monitor Image

## Requirements
- Packer >= v1.10.0
- Packer AWS, GCP and Azure plugins

To install the required plugins, run the following:

```shell
packer plugins install github.com/hashicorp/googlecompute
packer plugins install github.com/hashicorp/amazon
packer plugins install github.com/hashicorp/azure
```

## Build
To build the Scylla Monitor Image, make sure you have [Authentication](#authentication) set up, and run the following command from the `siren-devops/cluster/monitor` directory:

```shell
packer build -var monitor_version="4.6.1" scylla-monitor-template.json
```
You can build a specific cloud only by using the `-only` flag. for example:
```shell
# AWS only
packer build -only=amazon-ebs -var monitor_version="4.6.1" scylla-monitor-template.json

# GCP only
packer build -only=googlecompute -var monitor_version="4.6.1" scylla-monitor-template.json

# Azure only
packer build -only=azure-arm -var monitor_version="4.6.1" scylla-monitor-template.json
```
## Variables

The Scylla Monitor Image uses default variables that are declared in the packer template file, for example `aws_source_ami`, `gcp_project_id` etc.
You can override these default variables by creating a `variables.json` with the desired variable values, for example:

```json
{
  "monitor_version": "4.6.1",
  "aws_subnet_id": "your_aws_subnet_id",
  "gcp_project_id": "your_gcp_project_id",
  "gcp_zone": "your_gcp_zone"
}
```
And when running the packer build command, include the `-var-file` option to specify the `variables.json` file:

```shell
packer build -var-file=variables.json scylla-monitor-template.json
```

### Architecture

By default the image is built for `amd64`. To build an ARM image, pass `--arch arm64`:

```shell
packer build -var monitor_version="4.6.1" -var arch=arm64 scylla-monitor-template.json
```

### AWS AMI regions

By default the AMI is copied to all production regions: `us-west-2,us-east-2,eu-west-2,eu-west-1,eu-central-1,eu-north-1,eu-west-3,ca-central-1`.
To limit the copy to a specific region or set of regions (useful for testing), override `aws_ami_regions`:

```shell
# Single region
packer build -var monitor_version="4.6.1" -var aws_ami_regions=us-east-1 scylla-monitor-template.json

# Multiple specific regions
packer build -var monitor_version="4.6.1" -var aws_ami_regions=us-east-1,eu-west-1 scylla-monitor-template.json
```


## Authentication

### AWS
Ensure `aws_access_key_id` and `aws_secret_access_key` are configured either in a local credentials file (ex. `~/.aws/credentials`) or as environment variables.

#### GCP
Set your GCP service account key as an environment variable:
```shell
export GOOGLE_APPLICATION_CREDENTIALS="/path/to/your/service-account-file.json"
```

#### Azure
Log in with the Azure CLI; Packer uses that login:
```shell
az login
```

## Azure image

The Azure image is amd64 only. Packer publishes it to an Azure Compute Gallery
(`azure_gallery_name` in `azure_gallery_resource_group`) as a new version of the image
definition `azure_gallery_image_name`. The version is the build timestamp
(`YYYY.MMDD.HHMMSS`); the Monitoring version is in the `monitoring_version` tag.

The image definition must exist before the build. The **Build Cloud Images** workflow
creates it when it is missing. The workflow builds the Azure image only when `azure`
is listed in its `clouds` input.

## Deleting images

`delete_cloud_images.sh` removes images by their packer name (`monitor_image_name`) from
AWS (the AMI and its snapshot, in `aws_region` and every region in `aws_ami_regions`)
and from GCP (`gcp_project_id`). It is a dry run unless `--delete` is given:

```shell
# show what would be removed
./delete_cloud_images.sh --name scylladb-monitor-4-16-0-rc0-2026-06-28t11-42-58z

# a trailing * matches several builds; restrict to one cloud with --cloud aws|gcp
./delete_cloud_images.sh --name 'scylladb-monitor-4-16-0-rc*' --cloud aws

# actually delete
./delete_cloud_images.sh --name scylladb-monitor-4-16-0-rc0-2026-06-28t11-42-58z --delete
```

Only AMIs owned by the current AWS account are considered, so run it with the
credentials of the account that built the images. The same script is exposed as the
manual **Delete Cloud Images** GitHub Actions workflow, which uses the CI account
credentials; pick `action: dry-run` first to review the list, then re-run with `delete`.

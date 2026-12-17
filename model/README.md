# Pinned GGUF artifact and provenance

The exact model is identified in model_manifest.json. It is not stored in RIFT. The confirmed file is only present in the full CoalitionTravel source checkout as model-Q4_K_M 1.gguf (4,683,073,632 bytes; SHA-256 1731fe442315dbca7113323d66118961a28473dbfa3503060ea74d118a8d0805).

Archive provenance is not interchangeable: CoalitionTravel_AI_Engineering.zip is an older source archive and does not contain this GGUF or the v0.2.1 fine-tuning artifacts. CoalitionTravel_finetuning_dataset_v0.1.0.zip contains the older v0.1.0 dataset, not model weights. coalition_ft_seed0.zip contains a LoRA adapter bundle, not this merged Q4_K_M GGUF. The model freeze metadata is in the full checkout at finetuning/model_freeze.json. Do not substitute any of those artifacts for the pinned GGUF.

No public hosting location for this exact checksum was found. GitHub Releases cannot host this single 4.68 GB file because each asset must be under 2 GiB. The project owner must publish this exact GGUF to an approved host and set RIFT_GGUF_URL to its stable HTTPS URL. The setup script rejects a missing URL and verifies the pinned SHA-256 before registration.

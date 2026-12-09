<script lang="ts">
	// Shareable link of the current map view (04.11 UI-SPEC § 2.8, T-69): full canonical URL
	// wrapping cleanly (`overflow-wrap: anywhere`) with a copy button and `role="status"` outcome.
	import { GABARITS } from '#lib/data/carte-nationale.ts';

	interface Props {
		url: string;
	}

	let { url }: Props = $props();
	let statut = $state('');

	async function copier() {
		try {
			await navigator.clipboard.writeText(url);
			statut = GABARITS['T-69-v2'];
		} catch {
			statut = GABARITS['T-69-v3'];
		}
	}
</script>

<div class="carte-lien">
	<span class="carte-lien-etiquette">{GABARITS['T-69']}</span>
	<code class="carte-lien-url">{url}</code>
	<button type="button" class="bouton-secondaire" onclick={copier}>
		{GABARITS['T-69-v1']}
	</button>
	<span class="carte-lien-statut" role="status" aria-live="polite">{statut}</span>
</div>

<style>
	.carte-lien {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--s2) var(--s3);
		font-size: 14px;
		line-height: 1.4;
		color: var(--color-muted);
	}

	.carte-lien-etiquette {
		font-weight: 600;
		color: var(--color-ink);
	}

	.carte-lien-url {
		flex: 1 1 240px;
		min-width: 0;
		padding: var(--s1) var(--s2);
		border: 1px solid var(--color-line);
		border-radius: var(--radius-control);
		background: var(--color-panneau);
		color: var(--color-ink);
		overflow-wrap: anywhere;
	}

	.carte-lien-statut {
		min-height: 1.4em;
		color: var(--color-muted);
	}

	@media print {
		.carte-lien .bouton-secondaire,
		.carte-lien-statut {
			display: none;
		}
	}
</style>

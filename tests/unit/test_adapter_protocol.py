from ai_commerce_marketplace.adapters.base import CommerceAdapter
from ai_commerce_marketplace.adapters.internal import InternalMarketplaceAdapter


def test_internal_adapter_fits_the_protocol():
    adapter: CommerceAdapter = InternalMarketplaceAdapter(session=None)  # type: ignore[arg-type]
    assert adapter.name == "internal"

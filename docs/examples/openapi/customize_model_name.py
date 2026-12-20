from dataclasses import dataclass
from uuid import UUID, uuid4

from litestar import Litestar, get


@dataclass
class IdModel:
    __schema_name__ = "IdContainer"

    id: UUID


@get("/id", sync_to_thread=False)
def retrieve_id_handler() -> IdModel:
    return IdModel(id=uuid4())


app = Litestar(route_handlers=[retrieve_id_handler])

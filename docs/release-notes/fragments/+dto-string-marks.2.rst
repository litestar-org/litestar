.. change:: DTO: Stop requiring properties and computed fields in request data
    :type: bugfix

    ``DataclassDTO`` and ``MsgspecDTO`` required a model's properties in request data,
    and ``PydanticDTO`` its computed fields. Both are read-only and are no longer part of
    the inbound model.

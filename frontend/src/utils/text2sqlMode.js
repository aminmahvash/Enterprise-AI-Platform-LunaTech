export const supportsText2Sql = info => info?.capabilities?.text2sql === true || info?.text2sql_enabled === true

export const usesText2Sql = (info, selected) => supportsText2Sql(info) && selected === true

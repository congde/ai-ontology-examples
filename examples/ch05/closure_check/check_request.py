from pathlib import Path


def compare_ownership(request, request_tickets, record_owners):
    """Compare the requested ticket with each referenced record's ticket."""
    comparisons = []
    for record, owners in record_owners.items():
        comparisons.extend((request, ticket, record, owner) for ticket in request_tickets for owner in owners)
    return len(comparisons), [row for row in comparisons if row[1] != row[3]]


def main():
    from pyshacl import validate
    from rdflib import Graph, Namespace, RDF

    folder = Path(__file__).resolve().parent

    def read(name):
        return (folder / name).read_text(encoding="utf-8-sig")

    graph = Graph().parse(data=read("data.ttl"), format="turtle")
    shapes = Graph().parse(data=read("shapes.ttl"), format="turtle")
    ex = Namespace("https://example.org/enterprise/")
    targets = set(graph.subjects(RDF.type, ex.CloseRequest))
    conforms, _, _ = validate(graph, shacl_graph=shapes, inference="none")
    rows = [tuple(row) for row in graph.query(read("ownership.rq"))]
    pairs, mismatches = 0, []
    for request in targets:
        count, mismatched = compare_ownership(
            request, tuple(graph.objects(request, ex.forTicket)),
            {record: tuple(graph.objects(record, ex.forTicket))
             for record in graph.objects(request, ex.resolutionRecord)},
        )
        pairs += count
        mismatches.extend(mismatched)
    if sorted(mismatches) != sorted(rows):
        raise ValueError("处理结论归属检查与 SPARQL 结果不一致")
    print(f"候选申请数：{len(targets)}")
    print(f"形状通过：{conforms}")
    print(f"可比较配对数：{pairs}")
    print(f"明确错配行数：{len(rows)}")
    for row in rows:
        print(" ".join(str(value).rsplit("/", 1)[-1] for value in row))


if __name__ == "__main__":
    main()

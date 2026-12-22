import { describe, expect, it } from "vitest";
import { parseOrgCsv, parseOrgFile } from "./api";

describe("organization file", () => {
  it("reads departments and people from CSV", () => {
    const f = parseOrgCsv(
      "\uFEFF#dept,1,公司,\n#dept,2,研发部,1\nid,name,email,username,departments,active,manager\ne1,张三,z@c.cn,zs,2|1,1,\ne2,李四,,ls,2,离职,e1\n",
    );
    expect(f.departments).toEqual([
      { id: "1", name: "公司", parent: "" },
      { id: "2", name: "研发部", parent: "1" },
    ]);
    expect(f.people.map((p) => [p.id, p.departments, p.active, p.manager])).toEqual([
      ["e1", ["2", "1"], true, ""],
      ["e2", ["2"], false, "e1"],
    ]);
  });

  it("checks the JSON shape", () => {
    expect(parseOrgFile("o.json", '{"departments":[],"people":[]}').people).toEqual([]);
    expect(() => parseOrgFile("o.json", '{"people":[]}')).toThrow();
  });
});

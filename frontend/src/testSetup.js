// A183（issue 1424）：取数共用结果是模块级的，每个用例前清空，用例之间不串数据
import { beforeEach } from "vitest";
import { dropShared } from "./api.js";

beforeEach(() => dropShared());

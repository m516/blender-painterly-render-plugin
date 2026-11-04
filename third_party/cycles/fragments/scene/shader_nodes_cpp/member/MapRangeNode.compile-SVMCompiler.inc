void MapRangeNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_MAP_RANGE,
                    SVMNodeMapRange{
                        .range_type = range_type,
                        .value = compiler.input_float("Value"),
                        .from_min = compiler.input_float("From Min"),
                        .from_max = compiler.input_float("From Max"),
                        .to_min = compiler.input_float("To Min"),
                        .to_max = compiler.input_float("To Max"),
                        .steps = compiler.input_float("Steps"),
                        .result_offset = compiler.output("Result"),
                    });
}
